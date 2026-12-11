"""Cricket Analytics dashboard (Streamlit).

Run from the project root:
    streamlit run app/streamlit_app.py
LAN access for teammates (no auth, keep it on a trusted network):
    streamlit run app/streamlit_app.py --server.address 0.0.0.0

The global filters live here, in the entrypoint, so they persist across pages; pages read them
with data.current_filters().
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))  # `lib` importable in tests/LAN runs too
sys.path.append(str(Path(__file__).resolve().parents[1] / "src"))  # `cricket` where it isn't installed (hosted)

from lib import data
from lib.refresh_panel import refresh_panel

st.set_page_config(page_title="Cricket Analytics", page_icon=":material/sports_cricket:",
                   layout="wide")

LEVEL_LABELS = {"club": "Franchise & domestic", "international": "International"}
MATCH_FORMATS = {"t20": "T20", "odi": "ODI", "test": "Test"}
PHASE_LABELS = {"powerplay": "Powerplay", "middle": "Middle", "death": "Death"}


def _sanitize(key: str, valid: list) -> None:
    """Drop stale selections (e.g. a men's competition after switching to women)."""
    if key in st.session_state:
        cur = st.session_state[key]
        if isinstance(cur, list):
            st.session_state[key] = [v for v in cur if v in valid]
        elif cur not in valid:
            del st.session_state[key]


def sidebar_filters() -> data.Filters:
    with st.sidebar:
        st.markdown("### Filters")
        gender = st.segmented_control("Gender", ["male", "female"], key="f_gender",
                                      format_func=lambda g: "Men" if g == "male" else "Women",
                                      default="male", selection_mode="single") or "male"
        match_format = st.segmented_control(
            "Format", list(MATCH_FORMATS), key="f_match_format", format_func=MATCH_FORMATS.get,
            default="t20", selection_mode="single",
            help="ODI includes domestic one-day (50-over) matches; Test includes domestic first-class.") or "t20"
        levels = st.multiselect("Level", list(LEVEL_LABELS), key="f_format",
                                default=list(LEVEL_LABELS), format_func=LEVEL_LABELS.get)
        team_types = tuple(levels) or tuple(LEVEL_LABELS)
        full_members = "international" in team_types and st.toggle(
            "Internationals: full members only", key="f_full_members",
            help="Keep only internationals with an ICC full member on at least one side. Most T20Is are "
                 "between associate sides; this compares players against top-level opposition. Cricsheet "
                 "withholds all matches involving Afghanistan men, so none appear anywhere in the app.")

        comps = data.competitions(gender, team_types, match_format)
        comp_label = dict(zip(comps.competition_key, comps.competition_short_name + " · "
                              + comps.competition_name, strict=True))
        _sanitize("f_comp", list(comp_label))
        sel_comps = st.multiselect("Competition", list(comp_label), key="f_comp",
                                   format_func=comp_label.get, placeholder="All competitions")

        lo, hi = data.season_bounds()
        seasons = st.slider("Seasons (start year)", lo, hi, value=(max(lo, hi - 9), hi), key="f_seasons")

        base = data.Filters(gender=gender, match_format=match_format, team_types=team_types,
                            competitions=tuple(sel_comps), seasons=seasons, full_members=full_members)
        ms_sql, ms_params = base.match_set()
        teams = data.query(f"""
            SELECT franchise_name, count(*) AS n FROM marts.mart_team_match
            WHERE match_key IN ({ms_sql}) GROUP BY 1 ORDER BY n DESC, 1
        """, ms_params)["franchise_name"].tolist()
        _sanitize("f_team", [None, *teams])
        team = st.selectbox("Team", teams, index=None, key="f_team", placeholder="All teams")

        venues = data.query(f"""
            SELECT venue_key, any_value(venue_name || coalesce(', ' || venue_city, '')) AS label, count(*) AS n
            FROM marts.mart_match_context WHERE match_key IN ({ms_sql})
            GROUP BY 1 ORDER BY n DESC
        """, ms_params)
        vlabel = dict(zip(venues.venue_key, venues.label, strict=True))
        _sanitize("f_venue", [None, *vlabel])
        venue = st.selectbox("Venue", list(vlabel), index=None, key="f_venue",
                             format_func=vlabel.get, placeholder="All venues")

        if match_format == "test":
            phases = list(PHASE_LABELS)
            st.caption("Phase: not applicable to multi-day cricket.")
        else:
            phases = st.multiselect("Phase", list(PHASE_LABELS), key="f_phase",
                                    default=list(PHASE_LABELS), format_func=PHASE_LABELS.get)
        st.caption("Pages note which filters they apply.")

    return data.Filters(gender=gender, match_format=match_format, team_types=team_types, competitions=tuple(sel_comps),
                        seasons=seasons, franchise=team, venue_key=venue, full_members=full_members,
                        phases=tuple(phases) or data.PHASES)


try:
    data.snapshot_path()
except data.NoSnapshotError as exc:
    st.error(str(exc), icon=":material/error:")
    st.stop()

pages = [
    st.Page("views/overview.py", title="Overview", icon=":material/dashboard:", default=True),
    st.Page("views/player.py", title="Player Profile", icon=":material/person:"),
    st.Page("views/team.py", title="Team", icon=":material/groups:"),
    st.Page("views/venue.py", title="Venue", icon=":material/stadium:"),
    st.Page("views/head_to_head.py", title="Head-to-Head", icon=":material/compare_arrows:"),
    st.Page("views/match_centre.py", title="Match Centre", icon=":material/scoreboard:"),
    st.Page("views/impact.py", title="Impact", icon=":material/bolt:"),
    st.Page("views/above_average.py", title="Above Average", icon=":material/balance:"),
    st.Page("views/pressure.py", title="Dot-ball pressure", icon=":material/hourglass_bottom:"),
    st.Page("views/fantasy.py", title="Fantasy", icon=":material/stars:"),
    st.Page("views/fantasy_team.py", title="Fantasy team picker", icon=":material/how_to_reg:"),
    st.Page("views/scouting.py", title="Scouting", icon=":material/person_search:"),
    st.Page("views/form.py", title="Form", icon=":material/monitoring:"),
    st.Page("views/test_cricket.py", title="Test cricket", icon=":material/calendar_month:"),
    st.Page("views/umpires.py", title="Umpires & reviews", icon=":material/gavel:"),
    st.Page("views/fielding.py", title="Fielding", icon=":material/sports_handball:"),
    st.Page("views/matchups.py", title="Matchups", icon=":material/sports:"),
    st.Page("views/style_matchups.py", title="Style Matchups", icon=":material/category:"),
    st.Page("views/match_preview.py", title="IPL Match Preview", icon=":material/visibility:"),
    st.Page("views/season_trends.py", title="Season Trends", icon=":material/trending_up:"),
    # Local only: Ask needs a local Ollama model, and the review queue writes to the warehouse.
    *([] if data.HOSTED else [st.Page("views/ask.py", title="Ask (AI)", icon=":material/chat:"),
                              st.Page("views/review.py", title="Review queue", icon=":material/fact_check:")]),
]
nav = st.navigation(pages)
st.session_state["filters"] = sidebar_filters()
if not data.HOSTED:  # the hosted app gets new data from `cricket deploy-data`, not from a button
    with st.sidebar:
        st.divider()
        refresh_panel()
nav.run()
