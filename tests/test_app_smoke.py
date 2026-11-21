"""Smoke-test every dashboard page against the published snapshot (skipped if none exists).
Catches SQL errors, missing columns and Streamlit exceptions without a browser."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

PAGES = ["overview", "player", "team", "venue", "head_to_head", "matchups", "season_trends", "ask", "review"]
from cricket.config import Settings  # noqa: E402

_s = Settings()
HAS_SNAPSHOT = (_s.path(_s.paths.serving_dir) / "CURRENT").exists()


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("gender", ["male", "female"])
def test_page_renders(page, gender):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["f_gender"] = gender
    at.run()
    if page != "overview":
        at.switch_page(f"views/{page}.py")
        at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert not at.error, [e.value for e in at.error]
