"""Batter vs bowler matchups.

Pick a batter, then optionally a bowler. KPIs for the pair (balls, runs, strike rate,
dismissals, dot %, boundary %); strike rate by phase (fixed phase colours); the batter's
toughest bowlers (most dismissals) and most-punished bowlers (highest strike rate) with a
minimum-balls threshold; full table.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ph, pp = f.phase_sql()
flt = f"""gender = ? AND match_format = ? AND team_type IN ({', '.join('?' * len(f.team_types))})
          AND season_start_year BETWEEN ? AND ?
          {"AND competition_key IN (" + ",".join("?" * len(f.competitions)) + ")" if f.competitions else ""}
          AND {ph}"""
fp = [f.gender, f.match_format, *f.team_types, *f.seasons, *f.competitions, *pp]

st.title("Matchups")
batters = data.query(f"""
    SELECT batter_key, any_value(batter_name) AS name, sum(balls_faced) AS balls
    FROM marts.mart_matchups WHERE {flt} GROUP BY 1 HAVING sum(balls_faced) >= 60 ORDER BY balls DESC
""", fp)
if batters.empty:
    ui.empty_state()
    st.stop()
blabel = dict(zip(batters.batter_key, batters.name, strict=True))
c1, c2 = st.columns(2)
bk = c1.selectbox("Batter", list(blabel), format_func=blabel.get, key="mu_batter")
bowlers = data.query(f"""
    SELECT bowler_key, any_value(bowler_name) AS name, sum(balls_faced) AS balls
    FROM marts.mart_matchups WHERE batter_key = ? AND {flt} GROUP BY 1 ORDER BY balls DESC
""", [bk, *fp])
wlabel = dict(zip(bowlers.bowler_key, bowlers.name + " (" + bowlers.balls.astype(str) + " balls)", strict=True))
wk = c2.selectbox("Bowler (optional)", list(wlabel), index=None, format_func=wlabel.get,
                  key="mu_bowler", placeholder="All bowlers")
ui.applied_filters_caption(uses={"phase"})

pair = "AND bowler_key = ?" if wk else ""
pair_p = [wk] if wk else []
k = data.scalar_row(f"""
    SELECT sum(balls_faced) AS balls, sum(runs) AS runs, sum(dismissals) AS outs,
           sum(dot_balls) AS dots, sum(fours) AS fours, sum(sixes) AS sixes, sum(matches) AS matches
    FROM marts.mart_matchups WHERE batter_key = ? {pair} AND {flt}
""", [bk, *pair_p, *fp])
balls = k.get("balls") or 0
ui.kpi_row([
    ("Balls", ui.fmt(balls), None),
    ("Runs", ui.fmt(k.get("runs")), None),
    ("Strike rate", ui.fmt(100 * k["runs"] / balls if balls else None, 1), None),
    ("Dismissals", ui.fmt(k.get("outs")), "Bowler-credited (run-outs excluded)"),
    ("Dot %", ui.fmt(100 * k["dots"] / balls if balls else None, 1, "%"), None),
    ("Boundary %", ui.fmt(100 * (k["fours"] + k["sixes"]) / balls if balls else None, 1, "%"), None),
])
if wk and balls < 30:
    st.warning(f"Only {int(balls)} balls between these two: treat rates as anecdotal.", icon=":material/warning:")

phase = data.query(f"""
    SELECT phase, sum(balls_faced) AS balls, sum(runs) AS runs, sum(dismissals) AS dismissals,
           round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate
    FROM marts.mart_matchups WHERE batter_key = ? {pair} AND {flt} GROUP BY 1
""", [bk, *pair_p, *fp])
if f.has_phases:
    ui.chart_with_table(charts.phase_bars(phase, y="strike_rate", ytitle="Strike rate"), phase,
                        key="mu_phase", title="Strike rate by phase")

if not wk:
    st.subheader(f"{blabel[bk]} vs individual bowlers")
    min_b = st.slider("Minimum balls", 6, 120, 24, 6, key="mu_min")
    table = data.query(f"""
        SELECT any_value(bowler_name) AS bowler, sum(balls_faced) AS balls, sum(runs) AS runs,
               sum(dismissals) AS dismissals,
               round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate,
               round(100.0 * sum(dot_balls) / nullif(sum(balls_faced), 0), 1) AS dot_pct
        FROM marts.mart_matchups WHERE batter_key = ? AND {flt}
        GROUP BY bowler_key HAVING sum(balls_faced) >= ?
    """, [bk, *fp, min_b])
    if table.empty:
        ui.empty_state("No bowler has bowled that many balls to this batter in the selection.")
    else:
        c1, c2 = st.columns(2)
        tough = table.sort_values(["dismissals", "strike_rate"], ascending=[False, True]).head(10)
        easy = table.sort_values("strike_rate", ascending=False).head(10)
        with c1:
            ui.chart_with_table(charts.ranked_bars(tough, label="bowler", value="dismissals",
                                                   hover=["balls", "strike_rate"]),
                                tough, key="mu_tough", title="Dismissed most often by")
        with c2:
            ui.chart_with_table(charts.ranked_bars(easy, label="bowler", value="strike_rate", value_fmt=".1f",
                                                   hover=["balls", "dismissals"]),
                                easy, key="mu_easy", title="Scores fastest against")
ui.footer()
