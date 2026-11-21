"""Natural-language questions -> guarded DuckDB SQL -> answer, with a local LLM (Ollama).

Flow:
  1. build a prompt from the semantic layer (semantic.yaml) + the LIVE snapshot schema;
  2. the LLM writes SQL (temperature 0);
  3. guardrails validate and rewrite it (allowlist, single SELECT, forced LIMIT);
  4. run it on the hardened read-only snapshot connection with a timeout;
  5. on a validation or DB error, feed the error back for ONE repair attempt;
  6. append everything to logs/nlq_audit.jsonl (question, SQL, outcome).
The schema/rules prompt is identical across questions, so Ollama reuses its KV cache: only the
first question pays the full prompt-processing cost on a CPU-only machine.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pandas as pd
import yaml

from cricket.config import NlqCfg, Settings
from cricket.nlq.guardrails import UnsafeSqlError, extract_sql, validate_sql

log = logging.getLogger(__name__)

LLM = Callable[[str, str], str]  # (system prompt, user prompt) -> reply text


class NlqError(RuntimeError):
    pass


class QueryTimeoutError(NlqError):
    pass


@dataclass
class AskResult:
    question: str
    sql: str | None = None
    df: pd.DataFrame | None = None
    attempts: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    elapsed_s: float = 0.0
    model: str = ""

    @property
    def ok(self) -> bool:
        return self.error is None and self.df is not None


@lru_cache(maxsize=1)
def semantic() -> dict[str, Any]:
    return yaml.safe_load(resources.files("cricket.nlq").joinpath("semantic.yaml").read_text(encoding="utf-8"))


def allowed_tables() -> dict[str, str]:
    """table -> schema for every exposed table."""
    return {fq.split(".")[1]: fq.split(".")[0] for fq in semantic()["tables"]}


def schema_context(con: duckdb.DuckDBPyConnection) -> str:
    sem = semantic()
    hidden = [re.compile(p) for p in sem.get("hidden_column_patterns", [])]
    lines = []
    for fq, desc in sem["tables"].items():
        schema, table = fq.split(".")
        cols = con.execute(
            "SELECT column_name, data_type FROM duckdb_columns() WHERE schema_name = ? AND table_name = ? "
            "ORDER BY column_index", [schema, table]).fetchall()
        if not cols:
            continue
        shown = [f"{c} {t.lower()}" for c, t in cols if not any(h.search(c) for h in hidden)]
        lines.append(f"-- {desc}\n{fq}({', '.join(shown)})")
    return "\n\n".join(lines)


def build_system_prompt(con: duckdb.DuckDBPyConnection) -> str:
    sem = semantic()
    examples = "\n\n".join(f"Question: {e['q']}\n```sql\n{e['sql'].strip()}\n```" for e in sem["examples"])
    return (
        "You are an expert cricket analyst who writes DuckDB SQL. Translate the user's question into "
        "ONE read-only SQL query over the tables below. Reply with only the SQL in a ```sql block.\n\n"
        f"TABLES\n{schema_context(con)}\n\nRULES\n{sem['rules']}\n\nEXAMPLES\n{examples}"
    )


class OllamaChat:
    """Minimal Ollama /api/chat client (local only; no data leaves the machine)."""

    def __init__(self, cfg: NlqCfg, client: httpx.Client | None = None):
        self.cfg = cfg
        self.client = client or httpx.Client(timeout=cfg.timeout_s)

    def __call__(self, system: str, user: str) -> str:
        try:
            r = self.client.post(f"{self.cfg.ollama_url.rstrip('/')}/api/chat", json={
                "model": self.cfg.model, "stream": False, "keep_alive": "30m",
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "options": {"temperature": self.cfg.temperature, "num_ctx": self.cfg.num_ctx},
            })
        except httpx.ConnectError as exc:
            raise NlqError(f"Ollama is not running at {self.cfg.ollama_url}. Install it from https://ollama.com, "
                           f"then run: ollama pull {self.cfg.model}") from exc
        except httpx.TimeoutException as exc:
            raise NlqError(f"the model took longer than {self.cfg.timeout_s:.0f}s; try a smaller model "
                           "(CRICKET_NLQ__MODEL=qwen2.5-coder:3b)") from exc
        if r.status_code == 404:
            raise NlqError(f"model '{self.cfg.model}' not found. Run: ollama pull {self.cfg.model}")
        r.raise_for_status()
        return r.json()["message"]["content"]


def run_with_timeout(con: duckdb.DuckDBPyConnection, sql: str, timeout_s: float) -> pd.DataFrame:
    """Run on a fresh cursor in a worker thread; interrupt DuckDB if it overruns."""
    cur = con.cursor()
    box: dict[str, Any] = {}

    def work() -> None:
        try:
            box["df"] = cur.execute(sql).df()
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller below
            box["err"] = exc

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout_s)
    try:
        if t.is_alive():
            cur.interrupt()
            t.join(10)
            raise QueryTimeoutError(f"query exceeded {timeout_s:.0f}s and was cancelled")
        if "err" in box:
            raise box["err"]
        return box["df"]
    finally:
        cur.close()


def _audit(settings: Settings, res: AskResult) -> None:
    try:
        path = settings.path(settings.paths.logs_dir) / "nlq_audit.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": datetime.now(UTC).isoformat(timespec="seconds"), "model": res.model,
                "question": res.question, "sql": res.sql, "ok": res.ok, "error": res.error,
                "rows": None if res.df is None else len(res.df), "elapsed_s": round(res.elapsed_s, 2),
                "attempts": res.attempts,
            }, default=str) + "\n")
    except OSError:
        log.warning("could not write nlq audit log", exc_info=True)


def ask(question: str, settings: Settings, con: duckdb.DuckDBPyConnection, *, llm: LLM | None = None,
        system_prompt: str | None = None) -> AskResult:
    cfg = settings.nlq
    res = AskResult(question=question.strip(), model=cfg.model)
    t0 = time.monotonic()
    if not res.question:
        res.error = "empty question"
        return res
    if len(res.question) > 500:
        res.error = "question too long (500 characters max)"
        return res
    llm = llm or OllamaChat(cfg)
    system = system_prompt or build_system_prompt(con)
    user = f"Question: {res.question}"
    try:
        for attempt in range(1, cfg.max_attempts + 1):
            raw = llm(system, user)
            candidate = extract_sql(raw)
            entry: dict[str, Any] = {"attempt": attempt, "generated": candidate}
            res.attempts.append(entry)
            try:
                safe = validate_sql(candidate, allowed_tables(), max_rows=cfg.max_rows)
                entry["executed"] = safe
                df = run_with_timeout(con, safe, cfg.query_timeout_s)
                res.sql, res.df = safe, df
                break
            except (UnsafeSqlError, duckdb.Error) as exc:
                entry["error"] = str(exc).splitlines()[0][:300]
                log.info("nlq attempt %d rejected: %s", attempt, entry["error"])
                if attempt == cfg.max_attempts:
                    res.sql = entry.get("executed") or candidate
                    res.error = entry["error"]
                else:
                    user = (f"Question: {res.question}\n\nYour previous SQL:\n```sql\n{candidate}\n```\n"
                            f"failed with: {entry['error']}\nWrite a corrected query.")
    except NlqError as exc:
        res.error = str(exc)
    res.elapsed_s = time.monotonic() - t0
    _audit(settings, res)
    return res


def open_current_snapshot(settings: Settings) -> duckdb.DuckDBPyConnection:
    from cricket.publish.snapshot import connect_readonly, current_snapshot

    path: Path | None = current_snapshot(settings.path(settings.paths.serving_dir))
    if path is None:
        raise NlqError("no published snapshot; run `cricket publish`")
    return connect_readonly(path)
