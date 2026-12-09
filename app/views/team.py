"""Team.

KPIs: played / won / lost / tied & NR / win % / bat-first vs chasing win %.
Charts: win % by season (line), record vs each opponent (ranked bars), top batters / bowlers for
the team (ranked bars), partnerships: average stand by wicket (columns) and best pairs
(ranked bars), death bowlers' share of the death overs (ranked bars), captains (ranked bars, IPL 2008-2022 only), recent results (table).
Super-over wins count as wins.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Team")
teams = data.query(f"""
    SELECT franchise_name, count(*) AS n FROM marts.mart_team_match
    WHERE match_key IN ({ms}) GROUP BY 1 ORDER BY n DESC, 1
""", mp)["franchise_name"].tolist()
if not teams:
    ui.empty_state()
    st.stop()
default = teams.index(f.franchise) if f.franchise in teams else 0
team = st.selectbox("Team", teams, index=default, key="tm_team",
                    help="Renamed franchises are combined (e.g. Delhi Daredevils → Delhi Capitals).")
ui.applied_filters_caption(uses={"team", "venue"})

base = f"FROM marts.mart_team_match WHERE franchise_name = ? AND match_key IN ({ms})"
k = data.scalar_row(f"""
    SELECT count(*) AS played, count(*) FILTER (WHERE is_win) AS won, count(*) FILTER (WHERE is_loss) AS lost,
           count(*) FILTER (WHERE is_tie OR is_no_result OR is_draw) AS tied_nr,
           100.0 * count(*) FILTER (WHERE is_win) / nullif(count(*) FILTER (WHERE is_win OR is_loss), 0) AS win_pct,
           100.0 * count(*) FILTER (WHERE is_win AND batted_first)
                 / nullif(count(*) FILTER (WHERE (is_win OR is_loss) AND batted_first), 0) AS bat_first_win_pct,
           100.0 * count(*) FILTER (WHERE is_win AND NOT batted_first)
                 / nullif(count(*) FILTER (WHERE (is_win OR is_loss) AND NOT batted_first), 0) AS chase_win_pct
    {base}
""", [team, *mp])
ui.kpi_row([
    ("Played", ui.fmt(k["played"]), None),
    ("Won", ui.fmt(k["won"]), "Includes super-over / bowl-out wins"),
    ("Lost", ui.fmt(k["lost"]), None),
    ("Drawn / tied / NR", ui.fmt(k["tied_nr"]), None),
    ("Win %", ui.fmt(k["win_pct"], 1, "%"), "Of matches with a winner"),
    ("Bat first / chase win %", f"{ui.fmt(k['bat_first_win_pct'], 0, '%')} / {ui.fmt(k['chase_win_pct'], 0, '%')}", None),
])

c1, c2 = st.columns(2)
season = data.query(f"""
    SELECT season_start_year AS season, count(*) AS played, count(*) FILTER (WHERE is_win) AS won,
           round(100.0 * count(*) FILTER (WHERE is_win) / nullif(count(*) FILTER (WHERE is_win OR is_loss), 0), 1) AS win_pct,
           round(avg(runs_scored) FILTER (WHERE balls_faced > 0), 1) AS avg_score
    {base} GROUP BY 1 ORDER BY 1
""", [team, *mp])
with c1:
    ui.chart_with_table(charts.lines(season, x="season", y="win_pct", ytitle="Win %", value_fmt=".1f"),
                        season, key="tm_season", title="Win % by season")
opp = data.query(f"""
    SELECT opponent_franchise_name AS opponent, count(*) AS played, count(*) FILTER (WHERE is_win) AS won,
           count(*) FILTER (WHERE is_loss) AS lost,
           round(100.0 * count(*) FILTER (WHERE is_win) / nullif(count(*) FILTER (WHERE is_win OR is_loss), 0), 1) AS win_pct
    {base} GROUP BY 1 HAVING count(*) >= 3 ORDER BY played DESC LIMIT 15
""", [team, *mp])
with c2:
    if opp.empty:
        ui.empty_state("Fewer than 3 matches against any opponent in this selection.")
    else:
        ui.chart_with_table(charts.ranked_bars(opp, label="opponent", value="win_pct", value_fmt=".1f",
                                               hover=["played", "won", "lost"]),
                            opp, key="tm_opp", title="Win % by opponent (3+ matches)")

c1, c2 = st.columns(2)
bat = data.query(f"""
    SELECT player_name AS player, sum(runs) AS runs, sum(balls_faced) AS balls,
           round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate
    FROM marts.mart_batting_innings
    WHERE batting_franchise_name = ? AND match_key IN ({ms})
    GROUP BY player_key, player_name ORDER BY runs DESC LIMIT 10
""", [team, *mp])
bowl = data.query(f"""
    SELECT player_name AS player, sum(wickets) AS wickets, sum(legal_balls) AS balls,
           round(sum(runs_conceded) * 6.0 / nullif(sum(legal_balls), 0), 2) AS economy
    FROM marts.mart_bowling_innings
    WHERE bowling_franchise_name = ? AND match_key IN ({ms})
    GROUP BY player_key, player_name ORDER BY wickets DESC LIMIT 10
""", [team, *mp])
with c1:
    if not bat.empty:
        ui.chart_with_table(charts.ranked_bars(bat, label="player", value="runs", hover=["strike_rate", "balls"]),
                            bat, key="tm_bat", title=f"Top run-scorers for {team}")
with c2:
    if not bowl.empty:
        ui.chart_with_table(charts.ranked_bars(bowl, label="player", value="wickets", hover=["economy", "balls"]),
                            bowl, key="tm_bowl", title=f"Top wicket-takers for {team}")

if f.has_phases:
    st.subheader("Who bowls at the death")
    death = data.query(f"""
        SELECT any_value(player_name) AS player, sum(legal_balls) AS balls, sum(runs_conceded) AS runs,
               sum(wickets) AS wickets, round(6.0 * sum(runs_conceded) / nullif(sum(legal_balls), 0), 2) AS economy
        FROM marts.mart_bowling_phase
        WHERE bowling_franchise_name = ? AND phase = 'death' AND match_key IN ({ms})
        GROUP BY player_key
    """, [team, *mp])
    league = data.scalar_row(f"""
        SELECT 6.0 * sum(runs_conceded) / nullif(sum(legal_balls), 0) AS economy
        FROM marts.mart_bowling_phase WHERE phase = 'death' AND match_key IN ({ms})
    """, mp)
    if death.empty or death.balls.sum() == 0:
        ui.empty_state("No death overs bowled in this selection.")
    else:
        team_econ = 6 * death.runs.sum() / death.balls.sum()
        death["share_pct"] = (100 * death.balls / death.balls.sum()).round(1)
        death = death.sort_values("balls", ascending=False).head(10)
        ui.chart_with_table(charts.ranked_bars(death, label="player", value="share_pct", value_fmt=".1f",
                                               hover=["balls", "economy", "wickets"]),
                            death[["player", "share_pct", "balls", "economy", "wickets"]], key="tm_death",
                            title=f"Share of {team}'s death-over balls")
        st.caption(f"{team} concede {team_econ:.2f} an over at the death, against {league['economy']:.2f} for all "
                   "teams in the selection. Economy counts wides and no-balls against the bowler; byes do not.")

st.subheader("Partnerships")
c1, c2 = st.columns(2)
by_wkt = data.query(f"""
    SELECT wicket_no AS wicket, count(*) AS stands, sum(runs) AS runs,
           round(avg(runs), 1) AS runs_per_stand, count(*) FILTER (WHERE runs >= 50) AS fifty_plus
    FROM marts.mart_partnership
    WHERE batting_franchise_name = ? AND match_key IN ({ms}) AND wicket_no <= 10
    GROUP BY 1 ORDER BY 1
""", [team, *mp])
pairs = data.query(f"""
    SELECT player1_name || ' & ' || player2_name AS pair, count(*) AS stands, sum(runs) AS runs,
           round(avg(runs), 1) AS runs_per_stand, round(6.0 * sum(runs) / nullif(sum(balls), 0), 2) AS run_rate,
           max(runs) AS best
    FROM marts.mart_partnership
    WHERE batting_franchise_name = ? AND match_key IN ({ms})
    GROUP BY player1_key, player2_key, player1_name, player2_name HAVING count(*) >= 3
    ORDER BY runs DESC LIMIT 10
""", [team, *mp])
with c1:
    if not by_wkt.empty:
        ui.chart_with_table(charts.columns(by_wkt, x="wicket", y="runs_per_stand", ytitle="Runs per stand",
                                           value_fmt=".1f", xtitle="Wicket"),
                            by_wkt, key="tm_pship_wkt", title="Average stand by wicket")
with c2:
    if not pairs.empty:
        ui.chart_with_table(charts.ranked_bars(pairs, label="pair", value="runs",
                                               hover=["stands", "runs_per_stand", "run_rate"]),
                            pairs, key="tm_pship_pairs", title="Most runs together (3+ stands)")
st.caption("A stand's runs include extras. A retirement starts a new stand for the same wicket.")

cap = data.query(f"""
    SELECT captain_name AS captain, count(*) AS matches, count(*) FILTER (WHERE is_win) AS won,
           count(*) FILTER (WHERE is_loss) AS lost,
           round(100.0 * count(*) FILTER (WHERE is_win) / nullif(count(*) FILTER (WHERE is_win OR is_loss), 0), 1) AS win_pct
    {base} AND captain_key IS NOT NULL
    GROUP BY captain_key, captain_name ORDER BY matches DESC LIMIT 10
""", [team, *mp])
if not cap.empty:
    ui.chart_with_table(charts.ranked_bars(cap, label="captain", value="matches", hover=["won", "lost", "win_pct"]),
                        cap, key="tm_cap", title=f"Captains of {team}",
                        caption="Matches led. Captain data comes from the team IPL database and covers IPL "
                                "2008–2022 only (915 of 950 matches).")

st.subheader("Recent results")
recent = data.query(f"""
    SELECT strftime(t.start_date, '%Y-%m-%d') AS date, t.competition_short_name AS comp, t.opponent_name AS opponent,
           t.venue_name AS venue, t.runs_scored || '/' || t.wickets_lost AS score,
           t.runs_conceded || '/' || t.wickets_taken AS opp_score, dm.result_text AS result,
           t.captain_name AS captain
    FROM marts.mart_team_match t JOIN core.dim_match dm USING (match_key)
    WHERE t.franchise_name = ? AND t.match_key IN ({ms})
    ORDER BY t.start_date DESC LIMIT 25
""", [team, *mp])
st.dataframe(recent, width="stretch", hide_index=True)
ui.footer()
