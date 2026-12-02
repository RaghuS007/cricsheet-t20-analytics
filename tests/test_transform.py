"""When `cricket transform` rebuilds everything vs only the matches that changed."""

from __future__ import annotations

import json
from datetime import timedelta

from cricket.db import utcnow
from cricket.transform import dbt_fingerprint, full_refresh_reason


def _build(con, run_id: str, *, fingerprint: str, full: bool, days_ago: float = 0, select: str | None = None,
           status: str = "success") -> None:
    ts = utcnow() - timedelta(days=days_ago)
    con.execute("INSERT INTO ops.pipeline_run VALUES (?, 'transform', ?, ?, ?, ?)",
                [run_id, ts, ts, status, json.dumps({"fingerprint": fingerprint, "full_refresh": full,
                                                     "select": select})])


def test_first_build_is_full(con):
    assert full_refresh_reason(con, "abc", 7) == "no previous build"


def test_unchanged_code_builds_incrementally(con):
    _build(con, "r1", fingerprint="abc", full=True, days_ago=2)
    _build(con, "r2", fingerprint="abc", full=False, days_ago=1)
    assert full_refresh_reason(con, "abc", 7) is None


def test_code_change_forces_full(con):
    _build(con, "r1", fingerprint="old", full=True, days_ago=1)
    assert "changed" in full_refresh_reason(con, "new", 7)


def test_failed_and_partial_runs_do_not_count(con):
    _build(con, "r1", fingerprint="old", full=True, days_ago=2)
    _build(con, "r2", fingerprint="new", full=True, days_ago=1, status="failed")
    _build(con, "r3", fingerprint="new", full=False, days_ago=1, select="stg_enrich__player_attributes+")
    assert "changed" in full_refresh_reason(con, "new", 7)


def test_weekly_full_rebuild(con):
    _build(con, "r1", fingerprint="abc", full=True, days_ago=8)
    _build(con, "r2", fingerprint="abc", full=False, days_ago=1)
    assert "every 7 days" in full_refresh_reason(con, "abc", 7)


def test_fingerprint_ignores_line_endings(tmp_path):
    for eol in ("\n", "\r\n"):
        d = tmp_path / eol.encode().hex()
        (d / "models").mkdir(parents=True)
        (d / "models" / "m.sql").write_bytes(f"select 1{eol}from x{eol}".encode())
    a, b = (dbt_fingerprint(tmp_path / e.encode().hex()) for e in ("\n", "\r\n"))
    assert a == b
