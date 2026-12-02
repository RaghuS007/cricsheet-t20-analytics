"""On-demand data refresh, started from the dashboard's "Refresh from Cricsheet" button.

The dashboard must never write the warehouse itself (DuckDB allows one writer, and a Streamlit
script can be re-run or killed at any moment). So the button only *launches* a detached
background process:

    python -m cricket.refresh  ->  cricket run-all --skip-enrich  (ingest, transform, DQ, publish)

and the page polls a small JSON state file. The run takes the normal pipeline lock, so it can't
collide with the scheduled 06:30 run or a manual CLI run: if one is in progress the button is
disabled, and if one starts first the refresh exits with code 2 and says so. When it publishes,
the app picks up the new snapshot through data/serving/CURRENT like any other publish.

Enrichment is skipped (it can take 15+ minutes); the weekly scheduled run does it.

State file (logs/refresh_state.json):
    {"status": "running" | "success" | "failed" | "locked", "pid", "started_at", "finished_at",
     "requested_by", "exit_code", "log", "summary"}
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from filelock import FileLock, Timeout

from cricket.config import PROJECT_ROOT, Settings, get_settings
from cricket.db import utcnow

STATE_NAME = "refresh_state.json"
STARTUP_GRACE_S = 30          # time the job gets to start before a missing process counts as dead
KEEP_LOGS = 10                # refresh_*.log files kept in logs/


class RefreshBlocked(RuntimeError):
    """A refresh can't start now (one is running, the pipeline is busy, or cooldown)."""


# --- state file ---------------------------------------------------------------------------------

def state_path(settings: Settings) -> Path:
    return settings.path(settings.paths.logs_dir) / STATE_NAME


def read_state(settings: Settings) -> dict[str, Any] | None:
    try:
        return json.loads(state_path(settings).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _write_state(settings: Settings, state: dict[str, Any]) -> None:
    """Atomic write, so a page polling mid-write never reads half a file."""
    path = state_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state, indent=2, default=str), encoding="utf-8")
    os.replace(tmp, path)


def _ts(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


# --- process / lock probes ----------------------------------------------------------------------

def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def pipeline_busy(settings: Settings) -> bool:
    """True if any pipeline run (scheduled, CLI or a refresh) holds the writer lock right now."""
    wh = settings.path(settings.paths.warehouse)
    lock = FileLock(str(wh) + ".pipeline.lock", timeout=0)
    try:
        lock.acquire()
    except Timeout:
        return True
    lock.release()
    return False


# --- public API used by the dashboard -------------------------------------------------------------

def status(settings: Settings | None = None) -> dict[str, Any]:
    """Current refresh state plus derived fields the UI needs:
    running, busy (another pipeline run holds the lock), cooldown_until, elapsed_s, step."""
    s = settings or get_settings()
    st = dict(read_state(s) or {})
    now = utcnow()
    started = _ts(st.get("started_at"))
    past_grace = started is None or (now - started).total_seconds() > STARTUP_GRACE_S
    if st.get("status") == "running" and past_grace and not _pid_alive(st.get("pid")):
        # The job process is gone without recording a result (killed, reboot).
        st.update(status="failed", error="refresh process stopped unexpectedly")
    st["running"] = st.get("status") == "running"
    st["busy"] = not st["running"] and pipeline_busy(s)
    if started:
        end = _ts(st.get("finished_at")) or now
        st["elapsed_s"] = round((end - started).total_seconds())
    st["step"] = current_step(st.get("log")) if st["running"] else None
    cooldown = timedelta(minutes=s.dashboard.refresh_cooldown_min)
    finished = _ts(st.get("finished_at"))
    st["cooldown_until"] = (finished + cooldown) if (
        st.get("status") == "success" and finished and finished + cooldown > now) else None
    return st


def current_step(log_path: str | None) -> str | None:
    """Last '== step <name>' line of the job log, e.g. 'transform'."""
    if not log_path:
        return None
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()[-200:]
    except OSError:
        return None
    for line in reversed(lines):
        if "== step " in line:
            return line.split("== step ", 1)[1].split()[0]
    return "starting"


def start(settings: Settings | None = None, *, requested_by: str = "dashboard") -> dict[str, Any]:
    """Launch a detached refresh. Raises RefreshBlocked if one can't start now."""
    s = settings or get_settings()
    if not s.dashboard.allow_refresh:
        raise RefreshBlocked("Refreshing from the dashboard is turned off (dashboard.allow_refresh).")
    cur = status(s)
    if cur["running"]:
        raise RefreshBlocked("A refresh is already running.")
    if cur["busy"]:
        raise RefreshBlocked("A pipeline run (scheduled or manual) is in progress. Try again when it finishes.")
    if cur["cooldown_until"]:
        raise RefreshBlocked(f"Data was refreshed moments ago. Next refresh possible after "
                             f"{cur['cooldown_until']:%H:%M} UTC.")

    logs = s.path(s.paths.logs_dir)
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / f"refresh_{utcnow():%Y%m%dT%H%M%SZ}.log"
    _prune_logs(logs)

    kwargs: dict[str, Any] = {}
    if sys.platform == "win32":
        # Own process group, no console window: survives a Streamlit restart or page reload.
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    # Written *before* launching: the job overwrites it with its own pid and, later, the result.
    # (Writing after Popen could clobber the result of a job that already finished.)
    state = {"status": "running", "pid": None, "started_at": utcnow(), "finished_at": None,
             "requested_by": requested_by, "exit_code": None, "log": str(log_path), "summary": None}
    _write_state(s, state)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.Popen(
        [sys.executable, "-m", "cricket.refresh", str(log_path), requested_by],
        cwd=PROJECT_ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, close_fds=True, **kwargs)
    return {**state, "pid": proc.pid}


def _prune_logs(logs: Path) -> None:
    for old in sorted(logs.glob("refresh_*.log"))[:-(KEEP_LOGS - 1)]:
        with contextlib.suppress(OSError):
            old.unlink()


# --- the background job itself ------------------------------------------------------------------

def run_job(log_path: Path, requested_by: str, command: list[str] | None = None) -> int:
    """Run the pipeline, stream its output to log_path, record the outcome. Returns exit code."""
    s = get_settings()
    started = utcnow()
    state = {"status": "running", "pid": os.getpid(), "started_at": started, "finished_at": None,
             "requested_by": requested_by, "exit_code": None, "log": str(log_path), "summary": None}
    _write_state(s, state)
    cmd = command or [sys.executable, "-m", "cricket", "run-all", "--skip-enrich"]
    try:
        with open(log_path, "w", encoding="utf-8") as log:
            proc = subprocess.run(cmd, cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=log,
                                  text=True, encoding="utf-8", errors="replace", check=False)
            log.write(proc.stdout or "")
        code = proc.returncode
        summary = None
        with contextlib.suppress(ValueError):
            out = proc.stdout or ""
            summary = json.loads(out[out.index("{"):]) if "{" in out else None
    except Exception as exc:  # never leave the state stuck at "running"
        code, summary = 1, {"error": repr(exc)}
    state.update(status={0: "success", 2: "locked"}.get(code, "failed"), exit_code=code,
                 finished_at=utcnow(), summary=summary)
    _write_state(s, state)
    return code


if __name__ == "__main__":
    raise SystemExit(run_job(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "dashboard"))
