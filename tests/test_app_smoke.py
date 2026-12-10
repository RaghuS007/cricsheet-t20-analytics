"""Smoke-test every dashboard page against the published snapshot (skipped if none exists).
Catches SQL errors, missing columns and Streamlit exceptions without a browser."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

PAGES = ["overview", "player", "team", "venue", "head_to_head", "match_centre", "impact", "above_average",
         "pressure", "fantasy", "fantasy_team", "scouting", "form", "test_cricket", "umpires", "fielding",
         "matchups", "style_matchups", "match_preview", "season_trends",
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


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("mode", ["Bowler vs left / right-handers", "Leaders"])
@pytest.mark.parametrize("lead_kind", ["Batters vs a bowling type", "Bowlers vs a batting hand"])
def test_style_matchups_views(mode, lead_kind):
    """The page's default view is covered above; this runs the other two (and both leader lists)."""
    if mode != "Leaders" and lead_kind != "Batters vs a bowling type":
        pytest.skip("leader kind only matters in the Leaders view")
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["sm_mode"] = mode
    at.session_state["sm_lead_kind"] = lead_kind
    at.run()
    at.switch_page("views/style_matchups.py")
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
# Team: the by-wicket table, which any team that batted has; the 3+-stand pairs table can be
# empty on the 12-match CI fixture.
@pytest.mark.parametrize("page, column", [("player", "partner"), ("team", "wicket")])
def test_partnerships_render(page, column):
    """A mis-ordered SQL parameter once left the partners chart silently empty: check it has rows."""
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.run()
    at.switch_page(f"views/{page}.py")
    at.run()
    tables = [d.value for d in at.dataframe if column in d.value.columns]
    assert tables and not tables[0].empty, f"no {column} table on the {page} page"


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
def test_impact_bowling_view():
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["imp_role"] = "bowling"
    at.run()
    at.switch_page("views/impact.py")
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("opp", [True, False])
def test_above_average_bowling_view(opp):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["aa_role"] = "bowling"
    at.session_state["aa_opp"] = opp
    at.run()
    at.switch_page("views/above_average.py")
    at.run()
    assert not at.exception, [e.message for e in at.exception]
    assert not at.error, [e.value for e in at.error]


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("page", ["overview", "player", "venue", "above_average"])
def test_full_members_filter(page):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["f_full_members"] = True
    at.run()
    if page != "overview":
        at.switch_page(f"views/{page}.py")
        at.run()
    assert not at.exception and not at.error
    assert any("full members only" in c.value for c in at.caption)


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
def test_pressure_bowling_view():
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["pr_role"] = "bowling"
    at.session_state["pr_min"] = 60
    at.run()
    at.switch_page("views/pressure.py")
    at.run()
    assert not at.exception and not at.error
    # the 12-match CI fixture may have nobody with 60+ balls: then the empty state shows instead
    assert (any("Keep batters stuck more than average" in m.value for m in at.markdown)
            or any("Nobody has 60+ balls" in i.value for i in at.info))


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("role", ["batting", "bowling"])
def test_scouting_players_like(role):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["sc_role"] = role
    at.session_state["sc_uncapped"] = False
    at.session_state["sc_min_all"] = 30
    at.run()
    at.switch_page("views/scouting.py")
    at.run()
    assert not at.exception and not at.error
    ref = at.selectbox(key=f"sc_ref_{role}")
    if ref.options:                      # the small CI fixture may have nobody with enough balls
        ref.select_index(0).run()
        assert not at.exception and not at.error


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("role", ["batting", "bowling"])
def test_form_roles(role):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["fo_role"] = role
    at.session_state["fo_min"] = 20
    at.run()
    at.switch_page("views/form.py")
    at.run()
    assert not at.exception and not at.error


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
def test_test_cricket_player_lookup():
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["f_match_format"] = "test"
    at.session_state["tc_min"] = 3
    at.session_state["tc_minw"] = 5
    at.run()
    at.switch_page("views/test_cricket.py")
    at.run()
    assert not at.exception and not at.error
    # the small CI fixture may have no multi-day match (no picker) or nobody with 20+ innings
    pick = next((sb for sb in at.selectbox if sb.key == "tc_player"), None)
    if pick is not None and pick.options:
        pick.select_index(0).run()
        assert not at.exception and not at.error


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
@pytest.mark.parametrize("role", ["fielders", "wicketkeepers"])
def test_fielding_roles(role):
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=120)
    at.session_state["fi_role"] = role
    at.session_state[f"fi_min_{role}"] = 5
    at.run()
    at.switch_page("views/fielding.py")
    at.run()
    assert not at.exception and not at.error


@pytest.mark.skipif(not HAS_SNAPSHOT, reason="no published snapshot (run cricket publish)")
def test_fantasy_team_grand_league():
    at = AppTest.from_file(str(ROOT / "app" / "streamlit_app.py"), default_timeout=300)
    at.session_state["ft_n"] = 2
    at.run()
    at.switch_page("views/fantasy_team.py")
    at.run()
    assert not at.exception and not at.error
    button = next((b for b in at.button if b.key == "ft_gl"), None)
    if button is not None:               # the small CI fixture may not have 11 projected players
        button.click().run()
        assert not at.exception and not at.error
