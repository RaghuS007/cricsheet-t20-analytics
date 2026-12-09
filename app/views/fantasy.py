"""Fantasy: T20 fantasy points from mart_fantasy_points (rules: mart_fantasy_rules).

Average points per match (ranked bars, minimum-matches slider; hover splits batting / bowling /
fielding), best single performances (table) and the scoring rules (expander). Sidebar filters
apply except phase (points are per match); team = the player's own team. T20 only.
The fantasy XI picker lives on the IPL Match Preview page.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Fantasy")
st.caption("Fantasy points for every T20 match, scored with the app's own rules (modelled on common T20 "
           "fantasy games; see below). Pick a fantasy XI on the IPL Match Preview page.")
ui.applied_filters_caption(uses={"team", "venue"})
if f.match_format != "t20":
    ui.empty_state("Fantasy points are scored for T20 matches only. Pick T20 in the sidebar.")
    st.stop()

team_sql = "AND franchise_name = ?" if f.franchise else ""
team_p = [f.franchise] if f.franchise else []
min_m = st.slider("Minimum matches", 1, 50, 10, key="fa_min")
rows = data.query(f"""
    SELECT any_value(player_name) AS player, count(*) AS matches, round(avg(points), 1) AS avg_points,
           round(avg(bat_points), 1) AS batting, round(avg(bowl_points), 1) AS bowling,
           round(avg(field_points), 1) AS fielding, sum(points) AS total_points
    FROM marts.mart_fantasy_points
    WHERE match_key IN ({ms}) {team_sql}
    GROUP BY player_key HAVING count(*) >= ?
""", [*mp, *team_p, min_m])
if rows.empty:
    ui.empty_state(f"Nobody has {min_m}+ matches in this selection.")
    st.stop()

c1, c2 = st.columns(2)
for col, metric, title in ((c1, "avg_points", f"Average points per match ({min_m}+ matches)"),
                           (c2, "total_points", "Total points")):
    d = rows.sort_values(metric, ascending=False).head(12)
    with col:
        ui.chart_with_table(charts.ranked_bars(d, label="player", value=metric,
                                               value_fmt=".1f" if metric == "avg_points" else ",.0f",
                                               hover=["matches", "batting", "bowling", "fielding"]),
                            d, key=f"fa_{metric}", title=title)
st.caption("Every listed player scores 4 for being in the XI (impact substitutes included). Batting, bowling and "
           "fielding are averages per match in the hover and the table. Averages are highest where the opposition "
           "is weakest, so associate players lead on wide filters; turn on \"Internationals: full members only\" "
           "or pick competitions to compare like with like.")

st.subheader("Best single performances")
best = data.query(f"""
    SELECT strftime(start_date, '%Y-%m-%d') AS date, player_name AS player, franchise_name AS team,
           opp_franchise_name AS opponent, competition_short_name AS comp,
           CAST(runs AS INT) || ' (' || CAST(balls_faced AS INT) || ')' AS batting,
           CASE WHEN legal_balls > 0 THEN CAST(wickets AS INT) || '/' || CAST(runs_conceded AS INT) ELSE '–' END AS bowling,
           catches + stumpings + run_outs_direct + run_outs_shared AS fielding_dismissals,
           CAST(points AS INT) AS points
    FROM marts.mart_fantasy_points
    WHERE match_key IN ({ms}) {team_sql}
    ORDER BY points DESC LIMIT 20
""", [*mp, *team_p])
st.dataframe(best, hide_index=True, width="stretch")

with st.expander("Scoring rules"):
    st.dataframe(data.query("SELECT description AS rule, points FROM marts.mart_fantasy_rules"),
                 hide_index=True, width="stretch")
    st.caption("Only the highest batting milestone and the highest wicket haul score. Strike-rate points need 10+ "
               "balls faced and economy points 2+ overs. Super overs are excluded. The data records one fielder per "
               "run-out, so a shared run-out credits only the first-named fielder.")
ui.footer()
