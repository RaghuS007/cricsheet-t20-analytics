"""Text-to-SQL safety and behaviour. The LLM is faked: these tests pin the guardrails, not a model."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

from cricket.nlq import engine
from cricket.nlq.guardrails import UnsafeSqlError, extract_sql, validate_sql
from cricket.publish.snapshot import connect_readonly

ALLOWED = {"mart_batting_innings": "marts", "dim_player": "core"}


@pytest.mark.parametrize("sql", [
    "DROP TABLE core.dim_player",
    "SELECT 1; DROP TABLE core.dim_player",
    "INSERT INTO core.dim_player VALUES (1)",
    "UPDATE core.dim_player SET player_name = 'x'",
    "DELETE FROM core.dim_player",
    "CREATE TABLE x AS SELECT 1",
    "COPY core.dim_player TO 'C:/temp/out.csv'",
    "ATTACH 'C:/temp/other.db' AS o",
    "PRAGMA database_list",
    "SET threads = 64",
    "INSTALL httpfs",
    "LOAD httpfs",
    "CALL pragma_version()",
    "SELECT * FROM read_csv('C:/Windows/win.ini')",
    "SELECT * FROM 'C:/data/secret.parquet'",
    "SELECT * FROM glob('C:/*')",
    "SELECT getenv('USERNAME')",
    "SELECT * FROM raw.match_json",                  # not on the allowlist
    "SELECT * FROM staging.stg_cricsheet__matches",  # not on the allowlist
    "SELECT * FROM other.main.dim_player",           # catalog-qualified
    "WITH x AS (DELETE FROM core.dim_player RETURNING *) SELECT * FROM x",
    "SUMMARIZE core.dim_player",
    "",
])
def test_rejects_unsafe_sql(sql):
    with pytest.raises(UnsafeSqlError):
        validate_sql(sql, ALLOWED, max_rows=100)


def test_accepts_select_qualifies_tables_and_forces_limit():
    out = validate_sql("SELECT player_name FROM dim_player", ALLOWED, max_rows=50)
    assert "core.dim_player" in out and out.rstrip().endswith("LIMIT 50")


def test_caps_a_too_large_limit_and_keeps_a_small_one():
    assert validate_sql("SELECT 1 FROM core.dim_player LIMIT 100000", ALLOWED, max_rows=50).endswith("LIMIT 50")
    assert validate_sql("SELECT 1 FROM core.dim_player LIMIT 5", ALLOWED, max_rows=50).endswith("LIMIT 5")


def test_ctes_and_unions_are_allowed():
    sql = ("WITH t AS (SELECT player_key FROM core.dim_player) SELECT * FROM t "
           "UNION ALL SELECT player_key FROM marts.mart_batting_innings")
    assert "LIMIT 100" in validate_sql(sql, ALLOWED, max_rows=100)


def test_extract_sql_from_fenced_reply():
    assert extract_sql("Sure!\n```sql\nSELECT 1\n```\nHope that helps") == "SELECT 1"
    assert extract_sql("SELECT 2") == "SELECT 2"


@pytest.fixture
def snapshot(tmp_path: Path) -> Path:
    path = tmp_path / "snap.duckdb"
    with duckdb.connect(str(path)) as c:
        c.execute("CREATE SCHEMA core; CREATE SCHEMA marts;"
                  "CREATE TABLE core.dim_player AS SELECT 'p' || i AS player_key, 'Player ' || i AS player_name "
                  "FROM range(10) t(i);"
                  "CREATE TABLE marts.mart_batting_innings AS SELECT 'p1' AS player_key, 'Player 1' AS player_name, "
                  "50 AS runs, 30 AS balls_faced")
    return path


def test_hardened_connection_blocks_file_access_and_settings(snapshot, tmp_path):
    con = connect_readonly(snapshot)
    (tmp_path / "x.csv").write_text("a\n1\n")
    with pytest.raises(duckdb.Error):
        con.execute(f"SELECT * FROM read_csv('{(tmp_path / 'x.csv').as_posix()}')").fetchall()
    with pytest.raises(duckdb.Error):
        con.execute("SET enable_external_access = true")
    with pytest.raises(duckdb.Error):
        con.execute("CREATE TABLE core.y AS SELECT 1")  # read-only file
    con.close()


def test_long_query_is_interrupted(snapshot):
    con = connect_readonly(snapshot)
    with pytest.raises(engine.QueryTimeoutError):
        engine.run_with_timeout(con, "SELECT sum(hash(i)) FROM range(100000000000) t(i)", 0.5)
    con.close()


class FakeLLM:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, system, user):
        self.calls.append(user)
        return self.replies.pop(0)


def test_ask_repairs_once_after_rejection(snapshot, settings, monkeypatch):
    monkeypatch.setattr(engine, "allowed_tables", lambda: ALLOWED)
    llm = FakeLLM(["```sql\nDELETE FROM core.dim_player\n```",
                   "```sql\nSELECT player_name, runs FROM marts.mart_batting_innings\n```"])
    con = connect_readonly(snapshot)
    res = engine.ask("Who scored runs?", settings, con, llm=llm, system_prompt="sys")
    assert res.ok and res.df.iloc[0]["runs"] == 50
    assert len(res.attempts) == 2 and "only SELECT" in res.attempts[0]["error"]
    assert "failed with" in llm.calls[1]           # the error was fed back
    assert (settings.path(settings.paths.logs_dir) / "nlq_audit.jsonl").exists()
    con.close()


def test_ask_gives_up_cleanly(snapshot, settings, monkeypatch):
    monkeypatch.setattr(engine, "allowed_tables", lambda: ALLOWED)
    con = connect_readonly(snapshot)
    res = engine.ask("x", settings, con, llm=FakeLLM(["DROP TABLE a", "DROP TABLE b"]), system_prompt="s")
    assert not res.ok and res.df is None and "only SELECT" in res.error
    con.close()


def test_ollama_down_is_a_clear_error(settings):
    import httpx

    def refuse(req):
        raise httpx.ConnectError("refused")

    chat = engine.OllamaChat(settings.nlq, client=httpx.Client(transport=httpx.MockTransport(refuse)))
    with pytest.raises(engine.NlqError, match="ollama pull"):
        chat("s", "u")


ROOT = Path(__file__).resolve().parents[1]


def _has_snapshot() -> bool:
    from cricket.config import Settings

    s = Settings()
    return (s.path(s.paths.serving_dir) / "CURRENT").exists()


@pytest.mark.skipif(not _has_snapshot(), reason="no published snapshot")
def test_every_semantic_example_is_safe_and_runs_on_the_snapshot():
    """Every few-shot example the LLM is shown must itself pass the guardrails and execute.
    (On the small CI fixture some return zero rows; on the full data all return rows.)"""
    from cricket.config import Settings

    con = engine.open_current_snapshot(Settings())
    for ex in engine.semantic()["examples"]:
        safe = validate_sql(ex["sql"], engine.allowed_tables(), max_rows=200)
        engine.run_with_timeout(con, safe, 30)
    assert "marts.mart_batting_innings(" in engine.schema_context(con)
    con.close()
