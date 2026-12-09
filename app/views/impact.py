"""Impact: win probability added (WPA) in chases, from mart_chase_impact.

Batting or bowling. Leaders by total points and by points per chase (minimum-chases slider),
the biggest single-chase impacts, and one player's best and worst chases. Points = change in
the chasing side's win probability x 100, credited ball by ball (batter on strike / bowler).
T20 and one-day chases only: there is no win-probability model for a first innings or for
multi-day cricket. Sidebar filters apply; team = the player's own team.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Impact")
st.caption("Who swings chases: win probability added, in points (one point = one percentage point of the "
           "chasing side's chance of winning), summed ball by ball.")
if f.match_format == "test":
    ui.empty_state("Impact covers T20 and one-day chases only. Switch the format in the sidebar.")
    st.stop()

c1, c2 = st.columns([2, 1])
role = c1.radio("Role", ["batting", "bowling"], horizontal=True, key="imp_role",
                format_func=str.capitalize, label_visibility="collapsed")
min_c = c2.slider("Minimum chases (per-chase list)", 3, 60, 20, 1, key="imp_min")
ui.applied_filters_caption(uses={"team", "venue"})

team_sql = "AND franchise_name = ?" if f.franchise else ""
base = f"FROM marts.mart_chase_impact WHERE role = ? AND match_key IN ({ms}) {team_sql}"
bp = [role, *mp, *([f.franchise] if f.franchise else [])]

lead = data.query(f"""
    SELECT any_value(player_name) AS player, count(*) AS chases,
           round(100 * sum(wpa), 1) AS points, round(100 * avg(wpa), 2) AS points_per_chase,
           sum(runs) AS runs, sum(balls) AS balls, sum(wickets) AS {'outs' if role == 'batting' else 'wickets'},
           count(*) FILTER (WHERE team_won) AS chases_won
    {base} GROUP BY player_key
""", bp)
if lead.empty:
    ui.empty_state("No chases with a win probability in this selection.")
    st.stop()

hover = ["chases", "points_per_chase", "runs", "balls"]
c1, c2 = st.columns(2)
with c1:
    top = lead.sort_values("points", ascending=False).head(15)
    ui.chart_with_table(charts.ranked_bars(top, label="player", value="points", value_fmt="+.1f", hover=hover),
                        top, key="imp_total", title="Most points added")
with c2:
    per = lead[lead.chases >= min_c].sort_values("points_per_chase", ascending=False).head(15)
    if per.empty:
        ui.empty_state(f"Nobody has {min_c}+ chases in this selection.")
    else:
        ui.chart_with_table(charts.ranked_bars(per, label="player", value="points_per_chase", value_fmt="+.2f",
                                               hover=["chases", "points", "runs", "balls"]),
                            per, key="imp_per", title=f"Most points per chase ({min_c}+ chases)")

st.subheader("Biggest single-chase impacts")
detail = f"""
    SELECT strftime(i.start_date, '%Y-%m-%d') AS date, i.competition_short_name AS comp, i.player_name AS player,
           i.team_name AS team, t.opponent_name AS opponent,
           {"i.runs || ' (' || i.balls || ')'" if role == 'batting'
            else "i.wickets || '/' || i.runs || ' (' || i.balls || ' balls)'"} AS figures,
           round(100 * i.wpa, 1) AS points, CASE WHEN i.team_won THEN 'won' ELSE 'lost' END AS result
    FROM marts.mart_chase_impact i
    LEFT JOIN marts.mart_team_match t ON t.match_key = i.match_key AND t.team_key = i.team_key
    WHERE i.role = ? AND i.match_key IN ({ms}) {team_sql.replace('franchise_name', 'i.franchise_name')}"""
st.dataframe(data.query(detail + " ORDER BY i.wpa DESC LIMIT 15", bp), hide_index=True, width="stretch")
st.caption("A single chase can add more than 100 points when a player keeps winning back ground that others "
           "lose, e.g. a finisher who rescues the chase twice.")

st.subheader("One player's chases")
players = lead.sort_values("points", ascending=False)
pick = st.selectbox("Player", players.player.tolist(), index=None, key="imp_player",
                    placeholder="Pick a player to see their best and worst chases")
if pick:
    c1, c2 = st.columns(2)
    one = detail + " AND i.player_name = ?"
    c1.markdown("**Best**")
    c1.dataframe(data.query(one + " ORDER BY i.wpa DESC LIMIT 8", [*bp, pick]), hide_index=True, width="stretch")
    c2.markdown("**Worst**")
    c2.dataframe(data.query(one + " ORDER BY i.wpa LIMIT 8", [*bp, pick]), hide_index=True, width="stretch")

st.caption("Batting: the change on each ball faced, plus the ball the batter was dismissed on (a non-striker "
           "run out counts against the batter run out). Bowling: minus the change on every ball bowled, extras "
           "included. Chases only: runs scored batting first and wickets taken bowling first are not "
           "measured, so players whose teams mostly bat first are under-counted. The model knows only runs "
           "needed, balls left and wickets in hand." + (" Women's estimates are less reliable (see Match Centre)."
                                     if f.gender == "female" else ""))
ui.footer()
