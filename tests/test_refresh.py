"""Dashboard refresh job: state transitions, lock/cooldown guards, launch command.
No real pipeline runs here: the job is given a fake command, and Popen is captured."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import timedelta

import pytest
from filelock import FileLock

from cricket import refresh
from cricket.config import Settings
from cricket.db import utcnow


@pytest.fixture
def settings(tmp_path, monkeypatch) -> Settings:
    s = Settings(paths={"logs_dir": tmp_path / "logs", "warehouse": tmp_path / "wh" / "cricket.duckdb"},
                 dashboard={"allow_refresh": True, "refresh_cooldown_min": 10})
    (tmp_path / "wh").mkdir()
    monkeypatch.setattr(refresh, "get_settings", lambda: s)
    return s


def _fake(code: int, out: str = "") -> list[str]:
    script = ("import sys; print('== step ingest (attempt 1)', file=sys.stderr); "
              f"print({out!r}); sys.exit({code})")
    return [sys.executable, "-c", script]


def test_job_success_records_summary(settings, tmp_path):
    log = tmp_path / "logs" / "refresh_x.log"
    log.parent.mkdir()
    summary = {"run_id": "r1", "steps": {"publish": {"status": "ok"}}}
    assert refresh.run_job(log, "tester", _fake(0, "noise\n" + json.dumps(summary))) == 0
    st = refresh.read_state(settings)
    assert st["status"] == "success" and st["exit_code"] == 0 and st["requested_by"] == "tester"
    assert st["summary"] == summary and st["finished_at"]
    assert refresh.current_step(str(log)) == "ingest"


@pytest.mark.parametrize(("code", "expected"), [(1, "failed"), (2, "locked")])
def test_job_failure_states(settings, tmp_path, code, expected):
    log = tmp_path / "logs" / "r.log"
    log.parent.mkdir()
    assert refresh.run_job(log, "t", _fake(code)) == code
    assert refresh.read_state(settings)["status"] == expected


def test_success_starts_cooldown_and_blocks(settings):
    refresh._write_state(settings, {"status": "success", "pid": None, "started_at": utcnow(),
                                    "finished_at": utcnow()})
    st = refresh.status(settings)
    assert st["cooldown_until"] and not st["running"]
    with pytest.raises(refresh.RefreshBlocked, match="moments ago"):
        refresh.start(settings)


def test_old_success_has_no_cooldown(settings):
    old = utcnow() - timedelta(hours=1)
    refresh._write_state(settings, {"status": "success", "started_at": old, "finished_at": old})
    assert refresh.status(settings)["cooldown_until"] is None


def test_dead_job_is_reported_failed_after_grace(settings):
    long_ago = utcnow() - timedelta(minutes=5)
    refresh._write_state(settings, {"status": "running", "pid": 999_999_9, "started_at": long_ago})
    st = refresh.status(settings)
    assert st["status"] == "failed" and not st["running"]


def test_job_still_starting_counts_as_running(settings):
    refresh._write_state(settings, {"status": "running", "pid": None, "started_at": utcnow()})
    assert refresh.status(settings)["running"]
    with pytest.raises(refresh.RefreshBlocked, match="already running"):
        refresh.start(settings)


def test_busy_pipeline_blocks_start(settings):
    lock = FileLock(str(settings.path(settings.paths.warehouse)) + ".pipeline.lock")
    with lock:
        assert refresh.status(settings)["busy"]
        with pytest.raises(refresh.RefreshBlocked, match="in progress"):
            refresh.start(settings)
    assert not refresh.status(settings)["busy"]


def test_disabled_in_config(settings):
    settings.dashboard.allow_refresh = False
    with pytest.raises(refresh.RefreshBlocked, match="turned off"):
        refresh.start(settings)


def test_start_launches_detached_job(settings, monkeypatch):
    calls = {}

    class FakePopen:
        pid = 4242

        def __init__(self, args, **kw):
            calls["args"], calls["kw"] = args, kw

    monkeypatch.setattr(subprocess, "Popen", FakePopen)
    st = refresh.start(settings, requested_by="me")
    assert calls["args"][1:3] == ["-m", "cricket.refresh"] and calls["args"][-1] == "me"
    assert calls["kw"]["stdin"] == subprocess.DEVNULL
    if sys.platform == "win32":
        assert calls["kw"]["creationflags"] & subprocess.CREATE_NEW_PROCESS_GROUP
    assert st["pid"] == 4242
    # state was written before launch, so the page shows "running" immediately
    assert refresh.read_state(settings)["status"] == "running"
