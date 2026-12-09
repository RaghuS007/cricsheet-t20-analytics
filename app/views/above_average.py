"""Above Average: context-adjusted batting and bowling, from mart_player_context.

Each ball is compared with the average for its context (gender, format, competition, season,
phase), so eras, leagues and phases become comparable. Batting: runs above average, strike-rate
index, average index. Bowling: runs saved, economy index, wickets above average. Indexes: 100 =
average, higher = better. Leaders by total and by index (minimum-balls slider), and a full table.
All sidebar filters apply (phase too: the rows are per phase); team = the player's own team.
Optionally also adjusted for the opposition (mart_opponent_strength; on by default).
Not adjusted for venue or match situation.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()
ph, pp = f.phase_sql()

st.title("Above Average")
st.caption("Every ball compared with the average for its competition, season and phase, so a strike rate "
           "from 2010 and one from 2025, or from the powerplay and the death, can be compared fairly.")
c1, c2 = st.columns([2, 1])
role = c1.radio("Role", ["batting", "bowling"], horizontal=True, key="aa_role", format_func=str.capitalize,
                label_visibility="collapsed")
min_b = c2.slider("Minimum balls (index lists)", 60, 3000, 500, 60, key="aa_min")
opp = c1.toggle("Adjust for opposition", value=True, key="aa_opp",
                help="Also allow for the attacks faced (batting) or batting sides bowled to (bowling): facing a "
                     "weak attack raises what an average batter would have scored. Opponents are rated per season "
                     "from that season and the ones either side.")
sfx = "_opp" if opp else ""
ui.applied_filters_caption(uses={"team", "venue", "phase"})

team_sql = "AND franchise_name = ?" if f.franchise else ""
rows = data.query(f"""
    SELECT any_value(player_name) AS player, sum(balls) AS balls, sum(runs) AS runs, sum(outs) AS outs,
           sum(exp_runs{sfx}) AS exp_runs, sum(exp_outs{sfx}) AS exp_outs
    FROM marts.mart_player_context
    WHERE role = ? AND match_key IN ({ms}) AND {ph} {team_sql}
    GROUP BY player_key HAVING sum(balls) > 0
""", [role, *mp, *pp, *([f.franchise] if f.franchise else [])])
if rows.empty:
    ui.empty_state()
    st.stop()

if role == "batting":
    rows["runs_above_avg"] = (rows.runs - rows.exp_runs).round(0)
    rows["sr_index"] = (100 * rows.runs / rows.exp_runs).round(0)
    rows["avg_index"] = (100 * (rows.runs / rows.outs.where(rows.outs > 0))
                         / (rows.exp_runs / rows.exp_outs)).round(0)
    rows["strike_rate"] = (100 * rows.runs / rows.balls).round(1)
    total, idx1, idx2 = "runs_above_avg", "sr_index", "avg_index"
    titles = ("Runs above average", "Strike-rate index", "Average index")
    help_ = ("Runs off the bat minus what an average batter scores from the same balls in the same context. "
             "Strike-rate index: 100 = average pace for the context. Average index: runs per dismissal against "
             "the context's, so it rewards not getting out too. Dismissals include run-outs.")
    cols = ["player", "balls", "runs", "strike_rate", "runs_above_avg", "sr_index", "avg_index", "outs"]
else:
    rows["runs_saved"] = (rows.exp_runs - rows.runs).round(0)
    rows["economy_index"] = (100 * rows.exp_runs / rows.runs).round(0)
    rows["wickets_above_avg"] = (rows.outs - rows.exp_outs).round(1)
    rows["economy"] = (6 * rows.runs / rows.balls).round(2)
    total, idx1, idx2 = "runs_saved", "economy_index", "wickets_above_avg"
    titles = ("Runs saved", "Economy index", "Wickets above average")
    help_ = ("Runs saved: what an average bowler concedes from the same legal balls in the same context, minus "
             "what this bowler conceded (wides and no-balls count against the bowler, byes do not). Economy index: "
             "100 = average, higher = cheaper. Wickets above average: bowler-credited wickets minus the context "
             "rate.")
    cols = ["player", "balls", "runs", "economy", "runs_saved", "economy_index", "outs", "wickets_above_avg"]

c1, c2, c3 = st.columns(3)
# index lists need a minimum sample; totals (runs above average / saved, wickets above average) do not
for col, metric, title, minimum in ((c1, total, titles[0], 0), (c2, idx1, titles[1], min_b),
                                    (c3, idx2, titles[2], min_b if idx2.endswith("index") else 0)):
    d = rows[rows.balls >= minimum].dropna(subset=[metric]).sort_values(metric, ascending=False).head(12)
    with col:
        if d.empty:
            ui.empty_state(f"Nobody has {minimum}+ balls in this selection.")
        else:
            fmt = ".1f" if metric == "wickets_above_avg" else ",.0f"
            ui.chart_with_table(charts.ranked_bars(d, label="player", value=metric, value_fmt=fmt,
                                                   hover=["balls", "runs"]),
                                d[cols], key=f"aa_{metric}",
                                title=title + (f" ({minimum}+ balls)" if minimum else ""))
st.caption(help_ + (" Adjusted for the opposition faced." if opp else " Not adjusted for the opposition.")
           + " Not adjusted for venue or match situation. Each competition-season is its own yardstick: in "
             "T20 internationals most matches are between associate sides, so the average is low and strong "
             "associate batters score high indexes; turn on \"Internationals: full members only\" or pick competitions "
             "in the sidebar to compare like with like.")

st.subheader("All players")
table = rows[rows.balls >= min_b].sort_values(total, ascending=False)[cols]
st.dataframe(table, hide_index=True, width="stretch")
st.caption(f"Players with {min_b}+ balls in the selection, sorted by {titles[0].lower()}.")
ui.footer()
