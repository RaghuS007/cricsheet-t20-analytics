"""Head-to-Head between two teams.

KPIs: meetings, wins each, ties/NR, average score each. Charts: wins by season (grouped bars,
team A = slot 1, team B = slot 2, fixed whichever team is picked first), top performers in the
fixture (ranked bars), all results (table).
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Head-to-Head")
teams = data.query(f"""
    SELECT franchise_name, count(*) AS n FROM marts.mart_team_match
    WHERE match_key IN ({ms}) GROUP BY 1 ORDER BY n DESC, 1
""", mp)["franchise_name"].tolist()
if len(teams) < 2:
    ui.empty_state()
    st.stop()
c1, c2 = st.columns(2)
a = c1.selectbox("Team A", teams, index=teams.index(f.franchise) if f.franchise in teams else 0, key="h2h_a")
opps = data.query(f"""
    SELECT opponent_franchise_name AS o, count(*) AS n FROM marts.mart_team_match
    WHERE franchise_name = ? AND match_key IN ({ms}) GROUP BY 1 ORDER BY n DESC, 1
""", [a, *mp])["o"].tolist()
if not opps:
    ui.empty_state(f"{a} has no opponents in this selection.")
    st.stop()
b = c2.selectbox("Team B", opps, index=0, key="h2h_b", help="Only teams that have played Team A")
ui.applied_filters_caption(uses={"venue"})

rows = f"FROM marts.mart_team_match WHERE franchise_name = ? AND opponent_franchise_name = ? AND match_key IN ({ms})"
k = data.scalar_row(f"""
    SELECT count(*) AS played, count(*) FILTER (WHERE is_win) AS a_won, count(*) FILTER (WHERE is_loss) AS b_won,
           count(*) FILTER (WHERE is_tie OR is_no_result OR is_draw) AS other,
           avg(runs_scored) FILTER (WHERE balls_faced > 0) AS a_avg,
           avg(runs_conceded) FILTER (WHERE balls_bowled > 0) AS b_avg
    {rows}
""", [a, b, *mp])
ui.kpi_row([
    ("Meetings", ui.fmt(k["played"]), None),
    (f"{a} wins", ui.fmt(k["a_won"]), None),
    (f"{b} wins", ui.fmt(k["b_won"]), None),
    ("Drawn / tied / NR", ui.fmt(k["other"]), None),
    (f"{a} avg score", ui.fmt(k["a_avg"], 0), None),
    (f"{b} avg score", ui.fmt(k["b_avg"], 0), None),
])

by_season = data.query(f"""
    SELECT season_start_year AS season, ? AS team, count(*) FILTER (WHERE is_win) AS wins {rows} GROUP BY 1
    UNION ALL
    SELECT season_start_year, ?, count(*) FILTER (WHERE is_loss) {rows} GROUP BY 1
    ORDER BY 1
""", [a, a, b, *mp, b, a, b, *mp])
t = charts.tokens()
cmap = {a: t["series"][0], b: t["series"][1]}
ui.chart_with_table(charts.grouped_bars(by_season, x="season", y="wins", series="team", ytitle="Wins",
                                        color_map=cmap, order=[a, b], value_fmt=",.0f"),
                    by_season, key="h2h_season", title="Wins by season")

match_sql = f"SELECT match_key {rows}"
c1, c2 = st.columns(2)
bat = data.query(f"""
    SELECT player_name || ' (' || batting_franchise_name || ')' AS player, sum(runs) AS runs,
           round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate, count(*) AS innings
    FROM marts.mart_batting_innings WHERE match_key IN ({match_sql})
    GROUP BY player_key, player_name, batting_franchise_name ORDER BY runs DESC LIMIT 10
""", [a, b, *mp])
bowl = data.query(f"""
    SELECT player_name || ' (' || bowling_franchise_name || ')' AS player, sum(wickets) AS wickets,
           round(sum(runs_conceded) * 6.0 / nullif(sum(legal_balls), 0), 2) AS economy, count(*) AS innings
    FROM marts.mart_bowling_innings WHERE match_key IN ({match_sql})
    GROUP BY player_key, player_name, bowling_franchise_name ORDER BY wickets DESC, economy LIMIT 10
""", [a, b, *mp])
with c1:
    if not bat.empty:
        ui.chart_with_table(charts.ranked_bars(bat, label="player", value="runs", hover=["strike_rate", "innings"]),
                            bat, key="h2h_bat", title="Most runs in this fixture")
with c2:
    if not bowl.empty:
        ui.chart_with_table(charts.ranked_bars(bowl, label="player", value="wickets", hover=["economy", "innings"]),
                            bowl, key="h2h_bowl", title="Most wickets in this fixture")

st.subheader("Results")
res = data.query(f"""
    SELECT strftime(t.start_date, '%Y-%m-%d') AS date, t.competition_short_name AS comp, t.venue_name AS venue,
           t.runs_scored || '/' || t.wickets_lost AS team_a_score,
           t.runs_conceded || '/' || t.wickets_taken AS team_b_score, dm.result_text AS result
    FROM marts.mart_team_match t JOIN core.dim_match dm USING (match_key)
    WHERE t.franchise_name = ? AND t.opponent_franchise_name = ? AND t.match_key IN ({ms})
    ORDER BY t.start_date DESC
""", [a, b, *mp])
st.dataframe(res, width="stretch", hide_index=True)
ui.footer()
