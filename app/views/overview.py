"""Overview: the state of play for the current filters.

KPIs: matches, run rate, boundary %, dot %, average 1st-innings score, bat-first win %.
Charts: run rate by season (line, change over time), matches by season (columns, kept
separate rather than on a second y-axis), top run-scorers / wicket-takers (ranked bars),
how matches were decided (ranked bars, not a pie).
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()
ph, pp = f.phase_sql("fd.phase")
team_sql = "AND (bt.franchise_name = ? OR wt.franchise_name = ?)" if f.franchise else ""
team_params = [f.franchise, f.franchise] if f.franchise else []

st.title("Overview")
ui.applied_filters_caption(uses={"team", "venue", "phase"})

k = data.scalar_row(f"""
    SELECT count(DISTINCT fd.match_key)                                       AS matches,
           sum(fd.runs_total) * 6.0 / nullif(count(*) FILTER (WHERE fd.is_legal_ball), 0) AS run_rate,
           100.0 * count(*) FILTER (WHERE fd.is_four OR fd.is_six)
                 / nullif(count(*) FILTER (WHERE fd.is_ball_faced), 0)        AS boundary_pct,
           100.0 * count(*) FILTER (WHERE fd.is_dot_ball)
                 / nullif(count(*) FILTER (WHERE fd.is_legal_ball), 0)        AS dot_pct,
           sum(fd.n_dismissals)                                               AS wickets
    FROM core.fact_delivery fd
    JOIN core.dim_team bt ON bt.team_key = fd.batting_team_key
    JOIN core.dim_team wt ON wt.team_key = fd.bowling_team_key
    WHERE fd.match_key IN ({ms}) AND NOT fd.is_super_over AND {ph} {team_sql}
""", [*mp, *pp, *team_params])

if not k or not k.get("matches"):
    ui.empty_state()
    ui.footer()
    st.stop()

m = data.scalar_row(f"""
    SELECT avg(fm.inn1_runs) FILTER (WHERE fm.n_regulation_innings >= 2 AND NOT fm.is_dls) AS avg_first_innings,
           100.0 * avg(CASE WHEN fm.batting_first_won THEN 1 ELSE 0 END)
                 FILTER (WHERE fm.result_type = 'win')                          AS bat_first_win_pct
    FROM core.fact_match fm
    JOIN core.dim_team t1 ON t1.team_key = fm.team1_key
    JOIN core.dim_team t2 ON t2.team_key = fm.team2_key
    WHERE fm.match_key IN ({ms}) {"AND (t1.franchise_name = ? OR t2.franchise_name = ?)" if f.franchise else ""}
""", [*mp, *team_params])

ui.kpi_row([
    ("Matches", ui.fmt(k["matches"]), None),
    ("Run rate", ui.fmt(k["run_rate"], 2), "Runs per 6 legal balls (selected phases)"),
    ("Boundary %", ui.fmt(k["boundary_pct"], 1, "%"), "4s + 6s per ball faced"),
    ("Dot ball %", ui.fmt(k["dot_pct"], 1, "%"), "Legal balls with no run of any kind"),
    ("Avg 1st inns", ui.fmt(m.get("avg_first_innings"), 0),
     "Average first-innings score: full matches without DLS; all phases"),
    ("Bat-first win %", ui.fmt(m.get("bat_first_win_pct"), 1, "%"), "Of matches with a result"),
])

# --- trends -------------------------------------------------------------------------------
by_season = data.query(f"""
    SELECT c.season_start_year AS season,
           count(DISTINCT fd.match_key) AS matches,
           sum(fd.runs_total) * 6.0 / nullif(count(*) FILTER (WHERE fd.is_legal_ball), 0) AS run_rate
    FROM core.fact_delivery fd
    JOIN marts.mart_match_context c USING (match_key)
    JOIN core.dim_team bt ON bt.team_key = fd.batting_team_key
    JOIN core.dim_team wt ON wt.team_key = fd.bowling_team_key
    WHERE fd.match_key IN ({ms}) AND NOT fd.is_super_over AND {ph} {team_sql}
    GROUP BY 1 ORDER BY 1
""", [*mp, *pp, *team_params])

c1, c2 = st.columns(2)
with c1:
    ui.chart_with_table(charts.lines(by_season, x="season", y="run_rate", ytitle="Run rate"),
                        by_season, key="ov_rr", title="Run rate by season")
with c2:
    ui.chart_with_table(charts.columns(by_season, x="season", y="matches", ytitle="Matches"),
                        by_season, key="ov_matches", title="Matches by season")

# --- leaderboards -------------------------------------------------------------------------
st.subheader("Leaders")
min_balls = st.slider("Minimum balls faced / bowled for rate-based columns", 0, 1000, 120, 20,
                      key="ov_minballs")
bat_team = "AND batting_franchise_name = ?" if f.franchise else ""
bowl_team = "AND bowling_franchise_name = ?" if f.franchise else ""
fp = [f.franchise] if f.franchise else []
bat = data.query(f"""
    SELECT player_name AS player, sum(runs) AS runs, sum(balls_faced) AS balls,
           round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate,
           round(sum(runs) / nullif(sum(dismissals), 0), 1) AS average,
           sum(fours) AS fours, sum(sixes) AS sixes
    FROM marts.mart_batting_phase
    WHERE match_key IN ({ms}) AND {f.phase_sql()[0]} {bat_team}
    GROUP BY player_key, player_name HAVING sum(balls_faced) >= ?
    ORDER BY runs DESC LIMIT 10
""", [*mp, *f.phase_sql()[1], *fp, min_balls])
bowl = data.query(f"""
    SELECT player_name AS player, sum(wickets) AS wickets, sum(legal_balls) AS balls,
           round(sum(runs_conceded) * 6.0 / nullif(sum(legal_balls), 0), 2) AS economy,
           round(sum(runs_conceded) / nullif(sum(wickets), 0), 1) AS average,
           round(100.0 * sum(dot_balls) / nullif(sum(legal_balls), 0), 1) AS dot_pct
    FROM marts.mart_bowling_phase
    WHERE match_key IN ({ms}) AND {f.phase_sql()[0]} {bowl_team}
    GROUP BY player_key, player_name HAVING sum(legal_balls) >= ?
    ORDER BY wickets DESC, economy LIMIT 10
""", [*mp, *f.phase_sql()[1], *fp, min_balls])

c1, c2 = st.columns(2)
with c1:
    if bat.empty:
        ui.empty_state()
    else:
        ui.chart_with_table(charts.ranked_bars(bat, label="player", value="runs",
                                               hover=["strike_rate", "average", "balls"]),
                            bat, key="ov_bat", title="Most runs")
with c2:
    if bowl.empty:
        ui.empty_state()
    else:
        ui.chart_with_table(charts.ranked_bars(bowl, label="player", value="wickets",
                                               hover=["economy", "average", "balls"]),
                            bowl, key="ov_bowl", title="Most wickets")

# --- results ------------------------------------------------------------------------------
dec = data.query(f"""
    SELECT CASE fm.decided_by
             WHEN 'runs' THEN 'Won batting first' WHEN 'wickets' THEN 'Won chasing'
             WHEN 'super_over' THEN 'Super over' WHEN 'bowl_out' THEN 'Bowl-out'
             WHEN 'awarded' THEN 'Awarded' WHEN 'lost_fewer_wickets' THEN 'Fewer wickets lost'
             ELSE CASE fm.result_type WHEN 'no_result' THEN 'No result' WHEN 'tie' THEN 'Tie' ELSE 'Other' END
           END AS outcome,
           count(*) AS matches
    FROM core.fact_match fm
    JOIN core.dim_team t1 ON t1.team_key = fm.team1_key
    JOIN core.dim_team t2 ON t2.team_key = fm.team2_key
    WHERE fm.match_key IN ({ms}) {"AND (t1.franchise_name = ? OR t2.franchise_name = ?)" if f.franchise else ""}
    GROUP BY 1
""", [*mp, *team_params])
dec["share_pct"] = (100 * dec["matches"] / dec["matches"].sum()).round(1)
ui.chart_with_table(charts.ranked_bars(dec, label="outcome", value="share_pct", value_fmt=".1f",
                                       hover=["matches"]),
                    dec, key="ov_dec", title="How matches were decided (% of matches)")
ui.footer()
