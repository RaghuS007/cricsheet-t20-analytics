"""Smoke-test every dashboard page against the published snapshot (skipped if none exists).
Catches SQL errors, missing columns and Streamlit exceptions without a browser."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

PAGES = ["overview", "player", "team", "venue", "head_to_head", "matchups", "match_preview", "season_trends",
         "ask", "review"]
from cricket.config import Settings  # noqa: E402

_s = Settings()
HAS_SNAPSHOT = (_s.path(_s.paths.serving_dir) / "CURRENT").exists()


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("gender", ["male", "female"])
@pytest.mark.parametrize("match_format", ["t20", "odi", "test"])
def test_page_renders(page, gender, match_format):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["f_gender"] = gender
    at.session_state["f_match_format"] = match_format
    at.run()
    if page != "overview":
        at.switch_page(f"views/{page}.py")
        at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
def test_refresh_button_starts_job(monkeypatch):
    """The sidebar button launches the background job (stubbed here) and shows progress."""
    from cricket import refresh

    started = []
    monkeypatch.setattr(refresh, "status", lambda settings=None: {
        "status": "running" if started else None, "running": bool(started), "busy": False,
        "cooldown_until": None, "step": "transform", "elapsed_s": 5,
        "finished_at": None, "log": None})
    monkeypatch.setattr(refresh, "start", lambda settings=None, **kw: started.append(1) or {})
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.run()
    btn = at.sidebar.button(key="refresh_btn")
    assert btn.label == "Refresh from Cricsheet" and not btn.disabled
    btn.click().run()
    assert started, "button did not start a refresh"
    assert any("rebuilding tables" in i.value for i in at.sidebar.info)
