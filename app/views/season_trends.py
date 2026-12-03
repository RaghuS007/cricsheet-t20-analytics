"""Season Trends: how the game is changing.

Run rate by phase over seasons (three lines in the fixed phase colours, direct-labelled),
boundary % and dot % (separate single-series lines, never a second y-axis), average
1st-innings score, and a competition x season heatmap of run rate (one-hue sequential scale).
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ph, pp = f.phase_sql()
comp_sql = ("AND competition_key IN (" + ",".join("?" * len(f.competitions)) + ")") if f.competitions else ""
flt = f"""gender = ? AND match_format = ? AND competition_type IN ({', '.join('?' * len(f.team_types))})
          AND season_start_year BETWEEN ? AND ? {comp_sql}"""
fp = [f.gender, f.match_format, *f.team_types, *f.seasons, *f.competitions]

st.title("Season Trends")
ui.applied_filters_caption(uses={"phase"})

by_phase = data.query(f"""
    SELECT season_start_year AS season, phase,
           round(sum(runs) * 6.0 / nullif(sum(legal_balls), 0), 2) AS run_rate,
           round(100.0 * sum(fours + sixes) / nullif(sum(legal_balls), 0), 1) AS boundary_pct,
           round(100.0 * sum(dot_balls) / nullif(sum(legal_balls), 0), 1) AS dot_pct
    FROM marts.mart_season_trends WHERE {flt} AND {ph}
    GROUP BY 1, 2 ORDER BY 1
""", [*fp, *pp])
if by_phase.empty:
    ui.empty_state()
    st.stop()
by_phase["phase_label"] = by_phase["phase"].map({**charts.PHASE_LABEL, "none": "All overs"})
order = [charts.PHASE_LABEL[p] for p in charts.PHASE_ORDER if p in set(by_phase["phase"])] or ["All overs"]
ui.chart_with_table(
    charts.lines(by_phase, x="season", y="run_rate", series="phase_label", order=order,
                 color_map=charts.phase_colors(), ytitle="Run rate", height=360),
    by_phase.drop(columns="phase_label"), key="st_rr", title="Run rate by phase" if f.has_phases else "Run rate")

overall = data.query(f"""
    SELECT season_start_year AS season,
           round(100.0 * sum(fours + sixes) / nullif(sum(legal_balls), 0), 1) AS boundary_pct,
           round(100.0 * sum(dot_balls) / nullif(sum(legal_balls), 0), 1) AS dot_pct
    FROM marts.mart_season_trends WHERE {flt} AND {ph}
    GROUP BY 1 ORDER BY 1
""", [*fp, *pp])
c1, c2 = st.columns(2)
with c1:
    ui.chart_with_table(charts.lines(overall, x="season", y="boundary_pct", ytitle="Boundary %", value_fmt=".1f"),
                        overall, key="st_bnd", title="Boundary % (per legal ball)")
with c2:
    ui.chart_with_table(charts.lines(overall, x="season", y="dot_pct", ytitle="Dot ball %", value_fmt=".1f"),
                        overall, key="st_dot", title="Dot ball %")

ms, mp = f.match_set()
first = data.query(f"""
    SELECT c.season_start_year AS season, round(avg(fm.inn1_runs), 1) AS avg_first_innings, count(*) AS matches
    FROM core.fact_match fm JOIN marts.mart_match_context c USING (match_key)
    WHERE fm.match_key IN ({ms}) AND fm.n_regulation_innings >= 2 AND NOT fm.is_dls
    GROUP BY 1 ORDER BY 1
""", mp)
ui.chart_with_table(charts.lines(first, x="season", y="avg_first_innings", ytitle="Avg 1st-innings score",
                                 value_fmt=".0f"),
                    first, key="st_first", title="Average first-innings score (full, non-DLS matches)")

st.subheader("Run rate by competition and season")
heat = data.query(f"""
    WITH top AS (
        SELECT competition_key FROM marts.mart_season_trends WHERE {flt}
        GROUP BY 1 ORDER BY sum(legal_balls) DESC LIMIT 12
    )
    SELECT competition_short_name AS competition, season_start_year AS season,
           round(sum(runs) * 6.0 / nullif(sum(legal_balls), 0), 2) AS run_rate
    FROM marts.mart_season_trends
    WHERE {flt} AND {ph} AND competition_key IN (SELECT competition_key FROM top)
    GROUP BY 1, 2
""", [*fp, *fp, *pp])
if not heat.empty:
    ui.chart_with_table(charts.heatmap(heat, x="season", y="competition", z="run_rate", ztitle="Run rate"),
                        heat, key="st_heat",
                        caption="12 largest competitions in the selection. Darker = faster scoring.")
ui.footer()
