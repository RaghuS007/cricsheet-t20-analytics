"""End-to-end ingest against a mocked Cricsheet (no network)."""

from __future__ import annotations

import duckdb
import httpx
import pytest
from conftest import build_zip, make_match

from cricket.db import PipelineLockedError, pipeline_lock, writer_connection
from cricket.ingest.pipeline import run_ingest

PEOPLE = b"identifier,name,unique_name,key_cricinfo\naaaa1111,A Batter,A Batter,123\nbbbb2222,B Bowler,B Bowler,0456\n"
NAMES = b"identifier,name\naaaa1111,A. Batter\n"


@pytest.fixture
def fake_cricsheet(tmp_path):
    full = build_zip(tmp_path / "src_all.zip", {
        "1.json": make_match("T20"), "2.json": make_match("ODI"), "3.json": make_match("IT20")
    }).read_bytes()
    recent = build_zip(tmp_path / "src_recent.zip", {"4.json": make_match("T20")}).read_bytes()
    files = {
        "/downloads/all_json.zip": full,
        "/downloads/recently_added_7_json.zip": recent,
        "/register/people.csv": PEOPLE,
        "/register/names.csv": NAMES,
    }
    hits: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(req.url.path)
        if req.headers.get("If-Modified-Since"):
            return httpx.Response(304)
        return httpx.Response(200, content=files[req.url.path],
                              headers={"Last-Modified": "Tue, 03 Nov 2026 18:28:12 GMT"})

    return httpx.Client(transport=httpx.MockTransport(handler)), hits


def test_first_run_is_full_then_incremental(settings, fake_cricsheet):
    client, hits = fake_cricsheet
    s1 = run_ingest(settings, "run1", client=client)
    assert s1["mode"] == "full"
    assert s1["totals"]["matches_active"] == 3  # 1, 3 (full) + 4 (recent); ODI excluded

    s2 = run_ingest(settings, "run2", client=client)
    assert s2["mode"] == "incremental"
    assert all(step.get("load") == "skipped" or step.get("rows") == "skipped"
               for step in s2["steps"])
    assert s2["totals"] == s1["totals"]

    wh = str(settings.path(settings.paths.warehouse))
    with duckdb.connect(wh, read_only=True) as con:
        # IDs stay strings, so leading zeros survive
        assert con.execute("SELECT key_cricinfo FROM raw.people_registry "
                           "WHERE identifier='bbbb2222'").fetchone()[0] == "0456"
        runs = con.execute("SELECT run_id, status FROM ops.pipeline_run ORDER BY 1").fetchall()
        assert runs == [("run1", "success"), ("run2", "success")]


def test_force_full(settings, fake_cricsheet):
    client, _ = fake_cricsheet
    run_ingest(settings, "run1", client=client)
    assert run_ingest(settings, "run2", client=client, force_full=True)["mode"] == "full"


def test_concurrent_run_is_rejected(settings):
    # Another process holding the lock = a separate FileLock object on the same file.
    from filelock import FileLock

    wh = settings.path(settings.paths.warehouse)
    wh.parent.mkdir(parents=True, exist_ok=True)
    other = FileLock(str(wh) + ".pipeline.lock")
    other.acquire()
    try:
        with pytest.raises(PipelineLockedError), writer_connection(settings):
            pass
    finally:
        other.release()


def test_lock_is_reentrant_within_a_process(settings):
    # run-all holds the lock across steps; each step takes it again
    with pipeline_lock(settings), pipeline_lock(settings), writer_connection(settings) as con:
        assert con.execute("select 1").fetchone()[0] == 1
