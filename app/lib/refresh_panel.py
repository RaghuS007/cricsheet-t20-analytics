"""Sidebar "Refresh from Cricsheet" control.

The button only launches a background job (cricket.refresh); this module never touches the
warehouse. While the job runs, a fragment polls its state every few seconds, so only this small
panel re-renders, not the page. When the job publishes, the snapshot cache is cleared and the app
reruns on the new data.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime

import streamlit as st
from lib import data

from cricket import refresh
from cricket.config import get_settings

POLL_S = 3
STEP_LABELS = {
    "starting": "starting",
    "ingest": "downloading new matches",
    "transform": "rebuilding tables and running tests",
    "enrich": "enriching players",
    "dq": "running data-quality checks",
    "publish": "publishing the new data",
}
HELP = ("Downloads matches Cricsheet added in the last 7 days, rebuilds every table, runs the "
        "data-quality checks, and publishes. Takes about 1–2 minutes; pages keep working on the "
        "current data meanwhile. If any check fails, nothing changes.")


def _ago(ts: str | None) -> str:
    if not ts:
        return ""
    then = datetime.fromisoformat(ts)
    if then.tzinfo is None:          # the pipeline stores naive UTC
        then = then.replace(tzinfo=UTC)
    secs = (datetime.now(UTC) - then).total_seconds()
    if secs < 90:
        return "just now"
    if secs < 5400:
        return f"{secs / 60:.0f} min ago"
    if secs < 2 * 86400:
        return f"{secs / 3600:.0f} h ago"
    return f"{secs / 86400:.0f} days ago"


def refresh_panel() -> None:
    """Render inside `with st.sidebar:`."""
    if not get_settings().dashboard.allow_refresh:
        return
    st.markdown("### Data")
    cur = refresh.status()
    # Don't announce a refresh that finished before this browser session started.
    st.session_state.setdefault("refresh_seen", cur.get("finished_at"))
    if cur["running"]:
        _running()
    else:
        _idle(cur)


@st.fragment(run_every=POLL_S)
def _running() -> None:
    cur = refresh.status()
    if not cur["running"]:
        data.snapshot_path.clear()      # pick up the new CURRENT immediately
        st.rerun()                       # whole app: pages re-query the new snapshot
    step = STEP_LABELS.get(cur.get("step") or "starting", cur.get("step"))
    st.info(f"Refreshing: {step}… ({cur.get('elapsed_s', 0)} s)", icon=":material/sync:")
    st.caption("You can keep using the dashboard. It switches to the new data when done.")


def _idle(cur: dict) -> None:
    status = cur.get("status")
    finished = cur.get("finished_at")
    if finished and finished != st.session_state.get("refresh_seen"):
        st.session_state["refresh_seen"] = finished
        if status == "success":
            st.toast("Data refreshed from Cricsheet.", icon=":material/check_circle:")

    if status == "failed":
        step = refresh.current_step(cur.get("log")) or "unknown"
        st.error(f"Last refresh failed at **{step}** ({_ago(finished)}). The dashboard still shows "
                 f"the previous data. Log: `{cur.get('log')}`", icon=":material/error:")
    elif status == "locked":
        st.warning("Last refresh didn't run: another pipeline run was in progress.",
                   icon=":material/schedule:")

    info: dict = {}
    with contextlib.suppress(Exception):  # the panel must never break the page
        info = data.snapshot_info()
    lines = []
    if info.get("data_through"):
        lines.append(f"Data through {info['data_through']:%d %b %Y}")
    if status == "success" and finished:
        lines.append(f"refreshed {_ago(finished)} ({cur.get('elapsed_s', '?')} s)")
    if lines:
        st.caption(" · ".join(lines))

    disabled, why = False, None
    if cur["busy"]:
        disabled, why = True, "A scheduled or manual pipeline run is in progress."
    elif cur["cooldown_until"]:
        disabled, why = True, f"Just refreshed. Available again after {cur['cooldown_until']:%H:%M} UTC."
    if st.button("Refresh from Cricsheet", icon=":material/cloud_download:", disabled=disabled,
                 help=HELP, width="stretch", key="refresh_btn"):
        try:
            refresh.start()
        except refresh.RefreshBlocked as exc:
            st.warning(str(exc))
        else:
            st.rerun()
    if why:
        st.caption(why)
