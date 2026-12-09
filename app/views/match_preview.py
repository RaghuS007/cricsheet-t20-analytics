"""IPL match preview: the batter-vs-bowler matchups to watch between two franchises.

Pick two IPL franchises. Each squad defaults to the players who played for that franchise in
the latest IPL season and can be edited (e.g. to the actual playing XIs). For each side's
batters against the other side's bowlers: who the bowler has on top (most dismissals, lower
strike rate breaks ties) and who the batter has on top (highest strike rate), above a minimum
number of balls. History is every T20 the pair has met in, or IPL only. Sidebar filters are
not applied.
Fantasy XI: projected fantasy points (mart_fantasy_points) = the player's average over the last 3
years of men's T20s, with their IPL matches in that window weighted in (shrunk toward the all-T20
average by 10 matches); picked by cricket.fantasy.pick_xi (max 7 per side, 1+ keeper, 3+ bowlers).
Venue and opponent history are not used: in a 2024-26 IPL backtest they made picks slightly worse.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib import charts, data, ui

from cricket.fantasy import pick_xi

st.title("IPL Match Preview")
st.caption("Key batter-vs-bowler matchups between two IPL sides, from T20 matches only. "
           "Sidebar filters are not applied here.")

latest = data.scalar_row("""
    SELECT max(season_start_year) AS yr FROM marts.mart_team_match
    WHERE competition_short_name = 'IPL' AND gender = 'male'
""").get("yr")
if latest is None or pd.isna(latest):
    ui.empty_state("No IPL matches in the data.")
    st.stop()
latest = int(latest)

squads = data.query("""
    SELECT t.franchise_name, b.player_key, any_value(p.player_name) AS name,
           count(DISTINCT t.match_key) AS matches
    FROM marts.mart_team_match t
    JOIN core.bridge_match_player b ON b.match_key = t.match_key AND b.team_key = t.team_key
    JOIN core.dim_player p ON p.player_key = b.player_key
    WHERE t.competition_short_name = 'IPL' AND t.gender = 'male' AND t.season_start_year = ?
    GROUP BY 1, 2 ORDER BY 1, matches DESC, name
""", [latest])
teams = sorted(squads.franchise_name.unique())
if len(teams) < 2:
    ui.empty_state(f"Fewer than two IPL teams in {latest}.")
    st.stop()

all_players = data.query("""
    SELECT DISTINCT b.player_key, p.player_name AS name
    FROM marts.mart_team_match t
    JOIN core.bridge_match_player b ON b.match_key = t.match_key AND b.team_key = t.team_key
    JOIN core.dim_player p ON p.player_key = b.player_key
    WHERE t.competition_short_name = 'IPL' AND t.gender = 'male'
    ORDER BY name
""")
plabel = dict(zip(all_players.player_key, all_players.name, strict=True))

c1, c2 = st.columns(2)
team_a = c1.selectbox("Team 1", teams, index=0, key="mp_team_a")
team_b = c2.selectbox("Team 2", [t for t in teams if t != team_a], index=0, key="mp_team_b")


def squad_picker(col, team: str, key: str) -> list[str]:
    default = squads.loc[squads.franchise_name == team, "player_key"].tolist()
    # Reset the selection when the team changes; keep the user's edits otherwise.
    if st.session_state.get(f"{key}_team") != team:
        st.session_state[f"{key}_team"] = team
        st.session_state[key] = default
    return col.multiselect(f"{team} players", list(plabel), format_func=plabel.get, key=key)


with st.expander(f"Squads (default: players who played in IPL {latest}; edit to set the XIs)"):
    c1, c2 = st.columns(2)
    squad_a = squad_picker(c1, team_a, "mp_squad_a")
    squad_b = squad_picker(c2, team_b, "mp_squad_b")

c1, c2 = st.columns(2)
ipl_only = c1.toggle("IPL meetings only", value=False, key="mp_ipl_only",
                     help="Off: every T20 the pair has met in (IPL, internationals, other leagues). "
                          "ODIs are never included.")
min_balls = c2.slider("Minimum balls faced", 6, 60, 18, 6, key="mp_min_balls")


def matchups(batters: list[str], bowlers: list[str]) -> pd.DataFrame:
    if not batters or not bowlers:
        return pd.DataFrame()
    ipl = "AND competition_short_name = 'IPL'" if ipl_only else ""
    return data.query(f"""
        SELECT any_value(batter_name) || ' v ' || any_value(bowler_name) AS matchup,
               any_value(batter_name) AS batter, any_value(bowler_name) AS bowler,
               sum(balls_faced) AS balls, sum(runs) AS runs, sum(dismissals) AS dismissals,
               round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate,
               round(100.0 * sum(dot_balls) / nullif(sum(balls_faced), 0), 1) AS dot_pct,
               round(100.0 * (sum(fours) + sum(sixes)) / nullif(sum(balls_faced), 0), 1) AS boundary_pct
        FROM marts.mart_matchups
        WHERE gender = 'male' AND match_format = 't20' {ipl}
          AND batter_key IN ({', '.join('?' * len(batters))})
          AND bowler_key IN ({', '.join('?' * len(bowlers))})
        GROUP BY batter_key, bowler_key HAVING sum(balls_faced) >= ?
    """, [*batters, *bowlers, min_balls])


def show_side(batting: str, bowling: str, batters: list[str], bowlers: list[str], key: str) -> None:
    st.subheader(f"{batting} batters v {bowling} bowlers")
    table = matchups(batters, bowlers)
    if table.empty:
        ui.empty_state(f"No pair has met for {min_balls}+ balls. Lower the minimum or turn off IPL only.")
        return
    bowler_top = table[table.dismissals > 0].sort_values(
        ["dismissals", "strike_rate"], ascending=[False, True]).head(8)
    batter_top = table.sort_values(["strike_rate", "dismissals"], ascending=[False, True]).head(8)
    c1, c2 = st.columns(2)
    with c1:
        if bowler_top.empty:
            ui.empty_state("No dismissals in these matchups.")
        else:
            ui.chart_with_table(charts.ranked_bars(bowler_top, label="matchup", value="dismissals",
                                                   hover=["balls", "runs", "strike_rate"]),
                                bowler_top, key=f"{key}_bowl", title="Bowler on top (most dismissals)")
    with c2:
        ui.chart_with_table(charts.ranked_bars(batter_top, label="matchup", value="strike_rate",
                                               value_fmt=".1f", hover=["balls", "runs", "dismissals"]),
                            batter_top, key=f"{key}_bat", title="Batter on top (highest strike rate)")
    with st.expander(f"All {len(table)} matchups with {min_balls}+ balls"):
        st.dataframe(table.drop(columns="matchup").sort_values("balls", ascending=False),
                     width="stretch", hide_index=True)


show_side(team_a, team_b, squad_a, squad_b, "mp_ab")
show_side(team_b, team_a, squad_b, squad_a, "mp_ba")
st.caption("Dismissals are bowler-credited (run-outs excluded). Super overs excluded. "
           "Small samples are noisy: treat pairs under ~30 balls as anecdotal.")

st.subheader("Fantasy XI")
IPL_WEIGHT_K = 10  # matches: how far a player's IPL average is pulled toward their all-T20 average
team_of = {**{k: team_b for k in squad_b}, **{k: team_a for k in squad_a}}
proj = pd.DataFrame()
if team_of:
    proj = data.query(f"""
        WITH lim AS (SELECT max(start_date) AS d FROM marts.mart_fantasy_points WHERE gender = 'male'),
        w AS (
            SELECT m.* FROM marts.mart_fantasy_points m, lim
            WHERE m.gender = 'male' AND m.start_date > lim.d - INTERVAL 3 YEAR
              AND m.player_key IN ({', '.join('?' * len(team_of))})
        )
        SELECT player_key, any_value(player_name) AS player, count(*) AS matches, avg(points) AS avg_t20,
               count(*) FILTER (WHERE competition_short_name = 'IPL') AS ipl_matches,
               coalesce(sum(points) FILTER (WHERE competition_short_name = 'IPL'), 0) AS ipl_points,
               avg(legal_balls) AS balls_bowled, sum(stumpings) AS stumpings, any_value(inferred_role) AS role
        FROM w GROUP BY player_key
    """, list(team_of))
proj = proj[proj.matches >= 3] if not proj.empty else proj
if len(proj) < 11:
    ui.empty_state("Fewer than 11 players in the squads have 3+ T20 matches in the last 3 years.")
else:
    proj["team"] = proj.player_key.map(team_of)
    proj["proj"] = ((proj.ipl_points + IPL_WEIGHT_K * proj.avg_t20) / (proj.ipl_matches + IPL_WEIGHT_K)).round(1)
    proj["is_keeper"] = (proj.role == "wicket-keeper") | (proj.stumpings > 0)
    proj["is_bowler"] = proj.balls_bowled >= 12
    xi = pick_xi(proj)
    xi["label"] = xi.player + xi.captaincy.map({"C": " (C)", "VC": " (VC)", "": ""})
    xi["role"] = xi.apply(lambda r: "keeper" if r.is_keeper else ("bowler" if r.is_bowler else "batter"), axis=1)
    xi["projected"] = xi.proj
    xi["counted"] = xi.counted.round(1)
    table = xi[["player", "team", "role", "captaincy", "projected", "counted", "matches", "ipl_matches"]]
    ui.chart_with_table(charts.ranked_bars(xi, label="label", value="counted", value_fmt=".1f",
                                           hover=["team", "role", "projected"]),
                        table, key="mp_fantasy", title=f"Suggested XI: {xi.counted.sum():.0f} projected points")
    st.caption(f"{(xi.team == team_a).sum()} from {team_a}, {(xi.team == team_b).sum()} from {team_b}. "
               "Projected points: the player's average over the last 3 years of men's T20s, leaning towards their "
               "IPL matches; captain scores double, vice-captain 1.5x. Rules: at most 7 from one side, at least one "
               "keeper and three bowlers (2+ overs a match on average). One match is hard to predict: in a 2024–26 "
               "IPL backtest, XIs picked this way averaged about 495 points, against about 430 for a random XI and "
               "740 for the best possible. Venue and opponent history made picks slightly worse, so they are not "
               "used. Edit the squads above to the announced XIs before picking.")
ui.footer()
