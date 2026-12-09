"""Venue.

KPIs: matches, average 1st-innings score (par), chase win %, toss winners choosing to field.
Charts: run rate by phase, venue vs all venues in the selection (emphasis: venue in the accent,
baseline in gray; one measure on one axis), 1st-innings score by season (line), venue ranking
by par score (ranked bars, selected venue highlighted).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
# The venue picker on this page replaces the global venue filter for the "this venue" views.
base_f = data.Filters(gender=f.gender, match_format=f.match_format, team_types=f.team_types, competitions=f.competitions,
                      seasons=f.seasons, full_members=f.full_members)
ms, mp = base_f.match_set()

st.title("Venue")
venues = data.query(f"""
    SELECT venue_key, any_value(venue_name || coalesce(', ' || venue_city, '')) AS label, count(*) AS n
    FROM marts.mart_match_context WHERE match_key IN ({ms}) GROUP BY 1 ORDER BY n DESC
""", mp)
if venues.empty:
    ui.empty_state()
    st.stop()
vlabel = dict(zip(venues.venue_key, venues.label + " (" + venues.n.astype(str) + ")", strict=True))
keys = list(vlabel)
vk = st.selectbox("Venue", keys, index=keys.index(f.venue_key) if f.venue_key in keys else 0,
                  format_func=vlabel.get, key="vn_venue")
ui.applied_filters_caption(uses={"venue"})

v = data.scalar_row(f"""
    SELECT sum(matches) AS matches,
           sum(first_innings_runs) / nullif(sum(first_innings_count), 0) AS par,
           100.0 * sum(chase_wins) / nullif(sum(bat_first_wins) + sum(chase_wins), 0) AS chase_win_pct,
           100.0 * sum(toss_chose_field) / nullif(sum(toss_chose_field) + sum(toss_chose_bat), 0) AS field_first_pct,
           sum(runs) * 6.0 / nullif(sum(legal_balls), 0) AS run_rate,
           sum(sixes) * 1.0 / nullif(sum(matches), 0) AS sixes_per_match
    FROM marts.mart_venue_season
    WHERE venue_key = ? AND gender = ? AND match_format = ? AND season_start_year BETWEEN ? AND ?
      {"AND competition_key IN (" + ",".join("?" * len(f.competitions)) + ")" if f.competitions else ""}
""", [vk, f.gender, f.match_format, *f.seasons, *f.competitions])
ui.kpi_row([
    ("Matches", ui.fmt(v.get("matches")), None),
    ("Par score", ui.fmt(v.get("par"), 0), "Mean first-innings total"),
    ("Chase win %", ui.fmt(v.get("chase_win_pct"), 1, "%"), "Of matches won by either side"),
    ("Toss: chose to field", ui.fmt(v.get("field_first_pct"), 0, "%"), None),
    ("Run rate", ui.fmt(v.get("run_rate"), 2), None),
    ("Sixes / match", ui.fmt(v.get("sixes_per_match"), 1), None),
])

PHASE_RR = """
    SELECT ? AS scope, phase,
           sum(runs_total) * 6.0 / nullif(count(*) FILTER (WHERE is_legal_ball), 0) AS run_rate
    FROM core.fact_delivery
    WHERE match_key IN ({ms}) AND NOT is_super_over {venue}
    GROUP BY phase
"""
phase = pd.concat([
    data.query(PHASE_RR.format(ms=ms, venue="AND venue_key = ?"), ["This venue", *mp, vk]),
    data.query(PHASE_RR.format(ms=ms, venue=""), ["All venues", *mp]),
])
phase["phase"] = phase["phase"].map({**charts.PHASE_LABEL, "none": "All overs"})
phase["run_rate"] = phase["run_rate"].round(2)
t = charts.tokens()
c1, c2 = st.columns(2)
with c1:
    ui.chart_with_table(
        charts.grouped_bars(phase, x="phase", y="run_rate", series="scope", ytitle="Run rate",
                            color_map={"This venue": t["series"][0], "All venues": t["context"]},
                            order=["This venue", "All venues"], value_fmt=".2f"),
        phase, key="vn_phase", title="Run rate by phase vs all venues")
season = data.query("""
    SELECT season_start_year AS season, sum(matches) AS matches,
           round(sum(first_innings_runs) / nullif(sum(first_innings_count), 0), 1) AS avg_first_innings
    FROM marts.mart_venue_season WHERE venue_key = ? AND gender = ? AND match_format = ? AND season_start_year BETWEEN ? AND ?
    GROUP BY 1 ORDER BY 1
""", [vk, f.gender, f.match_format, *f.seasons])
with c2:
    ui.chart_with_table(charts.lines(season, x="season", y="avg_first_innings",
                                     ytitle="Avg 1st-innings score", value_fmt=".0f"),
                        season, key="vn_season", title="Average first-innings score by season")

st.subheader("Venue ranking by par score")
min_m = st.slider("Minimum matches", 5, 100, 15, 5, key="vn_min")
rank = data.query(f"""
    SELECT venue_key, any_value(venue_name || coalesce(', ' || venue_city, '')) AS venue, sum(matches) AS matches,
           round(sum(first_innings_runs) / nullif(sum(first_innings_count), 0), 1) AS par,
           round(100.0 * sum(chase_wins) / nullif(sum(bat_first_wins) + sum(chase_wins), 0), 1) AS chase_win_pct
    FROM marts.mart_venue_season
    WHERE gender = ? AND match_format = ? AND season_start_year BETWEEN ? AND ?
      {"AND competition_key IN (" + ",".join("?" * len(f.competitions)) + ")" if f.competitions else ""}
    GROUP BY 1 HAVING sum(matches) >= ? ORDER BY par DESC LIMIT 20
""", [f.gender, f.match_format, *f.seasons, *f.competitions, min_m])
if rank.empty:
    ui.empty_state()
else:
    sel = rank.loc[rank.venue_key == vk, "venue"]
    ui.chart_with_table(charts.ranked_bars(rank, label="venue", value="par", value_fmt=".1f",
                                           hover=["matches", "chase_win_pct"],
                                           highlight=sel.iloc[0] if len(sel) else None),
                        rank.drop(columns="venue_key"), key="vn_rank",
                        caption="The selected venue is highlighted when it is in the top 20.")
ui.footer()
