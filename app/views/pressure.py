"""Dot-ball pressure, from mart_dot_streak_curve and mart_dot_pressure.

1. Do dots bring wickets? Out % and boundary % on a ball, by how many dots in a row the batter had
   just faced (columns). League-wide for the selection; the team filter does not apply.
2. Who gets stuck (batting) / keeps batters stuck (bowling): stuck % = share of balls that are at
   least the third dot in a row the batter faced, ranked against the average for the same
   competition, season and phase (ranked bars, minimum-balls slider), and a full table.
No "cracks under pressure" ranking on purpose: in men's T20 a player's out-rate after 3+ dots does
not repeat between odd and even seasons (split-half correlation 0.12 batters, 0.02 bowlers). Stuck %
against average does (0.47 batters, 0.38 bowlers; 0.83-0.84 before allowing for the context).
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()
ph, pp = f.phase_sql()

st.title("Dot-ball pressure")
st.caption("Do runs of dot balls bring wickets, and who gets stuck on them?")
ui.applied_filters_caption(uses={"team", "venue", "phase"})

curve = data.query(f"""
    SELECT dots_before, sum(balls) AS balls, sum(outs) AS outs, sum(boundaries) AS boundaries
    FROM marts.mart_dot_streak_curve
    WHERE match_key IN ({ms}) AND {ph}
    GROUP BY 1 ORDER BY 1
""", [*mp, *pp])
if curve.empty:
    ui.empty_state()
    st.stop()

st.subheader("Do dots bring wickets?")
curve["dots_in_a_row"] = curve.dots_before.astype(int).astype(str).where(curve.dots_before < 5, "5+")
curve["out_pct"] = (100 * curve.outs / curve.balls).round(2)
curve["boundary_pct"] = (100 * curve.boundaries / curve.balls).round(2)
table = curve[["dots_in_a_row", "balls", "outs", "out_pct", "boundaries", "boundary_pct"]]
c1, c2 = st.columns(2)
for col, metric, title in ((c1, "out_pct", "Out % on the next ball"), (c2, "boundary_pct", "Boundary % on the next ball")):
    with col:
        fig = charts.columns(curve, x="dots_in_a_row", y=metric, ytitle=title.split(" on")[0],
                             value_fmt=".2f", xtitle="Dots in a row just faced")
        fig.update_xaxes(type="category")  # keep "5+" (otherwise read as numbers and dropped)
        ui.chart_with_table(fig, table, key=f"pr_{metric}", title=title)
after = curve[curve.dots_before >= 3]
none = curve[curve.dots_before == 0]
if not after.empty and not none.empty and after.balls.sum() >= 1000:
    o3, o0 = 100 * after.outs.sum() / after.balls.sum(), 100 * none.outs.sum() / none.balls.sum()
    change = o3 / o0 - 1
    verdict = ("dot balls on their own barely change the risk of a wicket" if abs(change) < 0.15 else
               f"the risk of a wicket is {abs(change):.0%} {'higher' if change > 0 else 'lower'} after a run of dots")
    st.caption(f"After 3+ dots in a row the batter is out on {o3:.2f}% of balls, against {o0:.2f}% after a "
               f"scoring shot: {verdict}. Balls faced, "
               "league-wide for the selection (the team filter does not apply here); wides excluded, run-outs of "
               "the striker included.")

st.subheader("Who gets stuck?")
c1, c2 = st.columns([2, 1])
role = c1.radio("Role", ["batting", "bowling"], horizontal=True, key="pr_role", format_func=str.capitalize,
                label_visibility="collapsed")
min_b = c2.slider("Minimum balls", 60, 3000, 500, 60, key="pr_min")
team_sql = "AND franchise_name = ?" if f.franchise else ""
rows = data.query(f"""
    SELECT any_value(player_name) AS player, sum(balls) AS balls, sum(dots) AS dots,
           sum(stuck_balls) AS stuck_balls, sum(exp_stuck_balls) AS exp_stuck_balls, sum(runs) AS runs,
           sum(outs) AS outs
    FROM marts.mart_dot_pressure
    WHERE role = ? AND match_key IN ({ms}) AND {ph} {team_sql}
    GROUP BY player_key HAVING sum(balls) >= ?
""", [role, *mp, *pp, *([f.franchise] if f.franchise else []), min_b])
if rows.empty:
    ui.empty_state(f"Nobody has {min_b}+ balls in this selection.")
    ui.footer()
    st.stop()
rows["stuck_pct"] = (100 * rows.stuck_balls / rows.balls).round(1)
rows["dot_pct"] = (100 * rows.dots / rows.balls).round(1)
rows["avg_stuck_pct"] = (100 * rows.exp_stuck_balls / rows.balls).round(1)
rows["vs_average"] = (100 * (rows.stuck_balls - rows.exp_stuck_balls) / rows.balls).round(1)
if role == "batting":
    rows["strike_rate"] = (100 * rows.runs / rows.balls).round(1)
    extra = "strike_rate"
    titles = ("Stuck more than average", "Stuck less than average")
    help_ = ("Stuck %: share of balls faced that were at least the third dot in a row. Ranked by points above or "
             "below the stuck % an average batter has on the same balls' competition, season and phase, so openers "
             "and finishers compare fairly. Big hitters often rank high and still score fast; it measures how a "
             "batter scores, not how well.")
else:
    rows["runs_per_over"] = (6 * rows.runs / rows.balls).round(2)
    extra = "runs_per_over"
    titles = ("Keep batters stuck more than average", "Keep batters stuck less than average")
    help_ = ("Stuck %: share of the bowler's balls (wides excluded) that were at least the third dot in a row the "
             "batter faced; the earlier dots may have come from the other end. Ranked by points above or below an "
             "average bowler in the same competition, season and phase. Runs per over here are off the bat only.")
cols = ["player", "balls", "vs_average", "stuck_pct", "avg_stuck_pct", "dot_pct", extra, "outs"]
c1, c2 = st.columns(2)
for col, sign, title in ((c1, 1, titles[0]), (c2, -1, titles[1])):
    # plot the gap as positive points either way, so the most extreme player is on top
    d = rows.assign(points=sign * rows.vs_average).sort_values("points", ascending=False).head(12)
    with col:
        ui.chart_with_table(charts.ranked_bars(d, label="player", value="points", value_fmt=".1f",
                                               hover=["stuck_pct", "avg_stuck_pct", "balls"]),
                            d[cols], key=f"pr_{role}_{sign}", title=f"{title}: points ({min_b}+ balls)")
st.caption(help_ + " Whether a player gets out more after a run of dots is not shown: it does not repeat from "
                   "one set of seasons to the next, so a ranking of it would be noise. In T20 internationals the "
                   "extremes are mostly associate players; turn on \"Internationals: full members only\" or pick "
                   "competitions to compare like with like.")

st.subheader("All players")
st.dataframe(rows.sort_values("vs_average", ascending=False)[cols], hide_index=True, width="stretch")
ui.footer()
