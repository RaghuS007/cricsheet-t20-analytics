"""Run dbt (staging -> core -> marts + tests) under the pipeline lock, and export Parquet.

dbt is invoked in-process through dbtRunner (no subprocess and no PATH issues on Windows). The
pipeline lock is held for the whole run, so a scheduled ingest can never write while dbt
rebuilds tables. Our own DuckDB connection is only opened briefly before and after dbt to
record the run: one process must not hold two differently-configured connections to the same
file.
"""

from __future__ import annotations

import hashlib
import logging
import os
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Any

from cricket.config import PROJECT_ROOT, Settings
from cricket.db import finish_run, pipeline_lock, start_run, utcnow, writer_connection

log = logging.getLogger(__name__)

DBT_DIR = PROJECT_ROOT / "dbt"
# Everything that decides what the tables contain. A change here makes the next run a full rebuild.
FINGERPRINT_PATHS = ("models", "macros", "seeds", "dbt_project.yml")


class TransformError(RuntimeError):
    pass


def _dbt_env(settings: Settings) -> None:
    os.environ["CRICKET_WAREHOUSE_PATH"] = settings.path(settings.paths.warehouse).as_posix()
    os.environ["CRICKET_DUCKDB__MEMORY_LIMIT"] = settings.duckdb.memory_limit
    os.environ.setdefault("DBT_SEND_ANONYMOUS_USAGE_STATS", "false")  # no telemetry


def _invoke(args: list[str]) -> tuple[bool, dict[str, int]]:
    from dbt.cli.main import dbtRunner  # heavy import, keep it lazy

    full = [*args, "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)]
    log.info("dbt %s", " ".join(args))
    res = dbtRunner().invoke(full)
    counts: Counter[str] = Counter()
    results = getattr(res.result, "results", None) or []
    for r in results:
        counts[str(getattr(r, "status", "unknown")).lower()] += 1
    if res.exception is not None:
        log.error("dbt raised: %r", res.exception)
    return bool(res.success), dict(counts)


def dbt_fingerprint(dbt_dir: Path = DBT_DIR) -> str:
    """Hash of the dbt code, seeds and project config (line endings normalised)."""
    h = hashlib.sha256()
    for name in FINGERPRINT_PATHS:
        path = dbt_dir / name
        files = [path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())
        for f in files:
            h.update(f.relative_to(dbt_dir).as_posix().encode() + b"\0")
            h.update(f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def full_refresh_reason(con, fingerprint: str, every_days: int) -> str | None:
    """Why the next whole-project build must be a full rebuild, or None to build incrementally
    (only matches that changed in raw). Partial (--select) runs don't count as builds."""
    built = """FROM ops.pipeline_run WHERE command = 'transform' AND status = 'success'
               AND json_extract_string(details, '$.select') IS NULL"""
    last = con.execute(f"SELECT json_extract_string(details, '$.fingerprint') {built} "
                       "ORDER BY finished_at DESC LIMIT 1").fetchone()
    if last is None:
        return "no previous build"
    if last[0] != fingerprint:
        return "dbt models, macros or seeds changed"
    last_full = con.execute(f"SELECT max(finished_at) {built} "
                            "AND json_extract_string(details, '$.full_refresh') = 'true'").fetchone()[0]
    if last_full is None or utcnow() - last_full > timedelta(days=every_days):
        return f"scheduled full rebuild (every {every_days} days)"
    return None


def run_transform(
    settings: Settings,
    run_id: str,
    *,
    select: str | None = None,
    export_parquet: bool = False,
    full_refresh: bool = False,
) -> dict[str, Any]:
    """`dbt build`, then optionally export marts/core to Parquet.

    Incremental by default: the models that parse match JSON (and fact_delivery) only process
    matches that changed in raw; everything downstream is rebuilt from them. A full rebuild runs
    when asked, when the dbt code or seeds changed since the last build, or every
    `orchestration.full_rebuild_every_days`. Partial (--select) runs are incremental unless asked."""
    _dbt_env(settings)
    fingerprint = dbt_fingerprint()
    summary: dict[str, Any] = {"run_id": run_id, "select": select, "fingerprint": fingerprint}
    with pipeline_lock(settings):
        with writer_connection(settings, acquire_lock=False) as con:
            reason = "requested" if full_refresh else (
                None if select else full_refresh_reason(con, fingerprint,
                                                        settings.orchestration.full_rebuild_every_days))
            start_run(con, run_id, "transform")
        args = ["build", *(["--full-refresh"] if reason else []), *(["--select", select] if select else [])]
        summary.update(args=args, full_refresh=reason is not None, full_refresh_reason=reason)
        log.info("transform: %s", f"full rebuild ({reason})" if reason else "incremental (changed matches only)")
        ok = False
        try:
            ok, counts = _invoke(args)
            summary["dbt"] = counts
            if ok and export_parquet:
                summary["parquet_dir"] = str(export_parquet_files(settings))
        finally:
            with writer_connection(settings, acquire_lock=False) as con:
                finish_run(con, run_id, "success" if ok else "failed", summary)
    if not ok:
        raise TransformError(f"dbt build failed: {summary.get('dbt')}")
    return summary


def export_parquet_files(settings: Settings) -> Path:
    """Write marts + core tables to data/exports/parquet/<schema>/<table>.parquet (ZSTD)."""
    out = settings.path(Path("data/exports/parquet"))
    for schema in ("marts", "core"):
        (out / schema).mkdir(parents=True, exist_ok=True)
    ok, _ = _invoke([
        "run-operation", "export_parquet",
        "--args", f"{{out_dir: '{out.as_posix()}', include_core: true}}",
    ])
    if not ok:
        raise TransformError("Parquet export failed")
    return out
