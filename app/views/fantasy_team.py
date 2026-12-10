"""Fantasy team picker for any T20 match, under Dream11, My11Circle or IPL Fantasy rules.

1. Platform (scoring + team rules; team rules editable, since none could be confirmed).
2. Two sides; squads default to each side's latest XI and can be edited to the announced XIs.
3. Player table: role and credits as the platform shows them (editable), projected points (read-only).
4. Best team (small leagues, head-to-head): the XI with the most projected points within the rules,
   captain = highest projection. Grand-league teams: cricket.fantasy_platforms.grand_league_teams.
Projections: mart_fantasy_points re-scored under the platform's rules (cricket.fantasy_platforms), last
3 years of the player's T20s, recent and same-competition matches weighted more. Sidebar filters apply
only through gender.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import streamlit as st
from lib import charts, data, ui

from cricket.fantasy_platforms import PLATFORMS, ROLES, TeamRules, best_team, grand_league_teams, project, score

MAX_PLAYERS = 24
N_SIMS = 200
f = data.current_filters()

st.title("Fantasy team picker")
st.caption("Pick fantasy teams for any T20 match: one best team for small leagues and head-to-heads, and a set of "
           "varied teams for grand leagues.")

platform = PLATFORMS[st.selectbox("Platform", list(PLATFORMS), key="ft_platform")]
st.caption(platform.note)
with st.expander("Team rules (check them in the platform's app)"):
    t = platform.team
    c1, c2 = st.columns(2)
    budget = c1.number_input("Credits budget", 50.0, 200.0, t.budget, 0.5, key=f"ft_budget_{platform.name}")
    max_side = c2.number_input("Most players from one side", 6, 11, t.max_per_side, 1, key=f"ft_side_{platform.name}")
    cols = st.columns(4)
    rmin, rmax = {}, {}
    for col, r in zip(cols, ROLES, strict=True):
        rmin[r] = col.number_input(f"{r} at least", 0, 11, t.role_min[r], 1, key=f"ft_min_{platform.name}_{r}")
        rmax[r] = col.number_input(f"{r} at most", 0, 11, t.role_max[r], 1, key=f"ft_max_{platform.name}_{r}")
rules = TeamRules(size=11, budget=budget, max_per_side=int(max_side), role_min=rmin, role_max=rmax,
                  captain=t.captain, vice_captain=t.vice_captain)

# --- sides and squads ----------------------------------------------------------------------
teams = data.query("""
    SELECT team_key, any_value(team_name) AS team, max(start_date) AS last_match,
           arg_max(competition_short_name, start_date) AS competition,
           arg_max(match_key, start_date) AS last_match_key
    FROM marts.mart_team_match
    WHERE gender = ? AND match_format = 't20'
      AND start_date >= (SELECT max(start_date) FROM marts.mart_team_match) - INTERVAL 730 DAY
    GROUP BY team_key ORDER BY last_match DESC
""", [f.gender])
if len(teams) < 2:
    ui.empty_state("Not enough recent T20 sides for this gender.")
    st.stop()
names = dict(zip(teams.team_key, teams.team + " (" + teams.competition + ")", strict=True))
c1, c2 = st.columns(2)
side_a = c1.selectbox("Side A", list(names), index=0, format_func=names.get, key="ft_a")
side_b = c2.selectbox("Side B", [k for k in names if k != side_a], index=0, format_func=names.get, key="ft_b")
team_name = dict(zip(teams.team_key, teams.team, strict=True))


def side_players(team_key: str) -> tuple[dict, list]:
    """Players who played for the side in the last 2 years (label by key) and its latest XI."""
    pool = data.query("""
        SELECT b.player_key, any_value(p.player_name) AS player, max(m.start_date) AS last_played
        FROM core.bridge_match_player b
        JOIN marts.mart_match_context m ON m.match_key = b.match_key
        LEFT JOIN core.dim_player p ON p.player_key = b.player_key
        WHERE b.team_key = ? AND m.match_format = 't20'
          AND m.start_date >= (SELECT max(start_date) FROM marts.mart_match_context) - INTERVAL 730 DAY
        GROUP BY 1 ORDER BY last_played DESC
    """, [team_key])
    latest = teams.set_index("team_key").last_match_key[team_key]
    xi = data.query("SELECT player_key FROM core.bridge_match_player WHERE match_key = ? AND team_key = ?",
                    [latest, team_key]).player_key.tolist()
    return dict(zip(pool.player_key, pool.player.fillna(pool.player_key), strict=True)), xi


squads = {}
c1, c2 = st.columns(2)
for col, side in ((c1, side_a), (c2, side_b)):
    pool, xi = side_players(side)
    squads[side] = col.multiselect(f"{team_name[side]} players", list(pool), default=[k for k in xi if k in pool],
                                   format_func=lambda k, pool=pool: pool.get(k, k), key=f"ft_squad_{side}")
st.caption("Defaults to each side's latest XI in the data. Change them to the announced playing XIs (and impact "
           "substitutes) after the toss: the data lags real matches by a few days.")
keys = [k for s in (side_a, side_b) for k in squads[s]]
if len(keys) < 11:
    ui.empty_state("Pick at least 11 players across the two sides.")
    st.stop()
if len(keys) > MAX_PLAYERS:
    ui.empty_state(f"Pick at most {MAX_PLAYERS} players (the two playing XIs and their substitutes).")
    st.stop()

# --- projections ---------------------------------------------------------------------------
hist = data.query(f"""
    SELECT m.* FROM marts.mart_fantasy_points m
    WHERE m.gender = ? AND m.player_key IN ({', '.join('?' * len(keys))})
      AND m.start_date >= (SELECT max(start_date) FROM marts.mart_fantasy_points) - INTERVAL 1095 DAY
""", [f.gender, *keys])
hist["is_bowler"] = hist.inferred_role.eq("bowler")
hist["pts"] = score(hist, platform.scoring)
competition = teams.set_index("team_key").competition[side_a]
as_of = hist.start_date.max() if not hist.empty else pd.Timestamp.today()
proj, draws = project(hist, keys, competition, as_of, n_sims=N_SIMS)

info = data.query(f"""
    SELECT p.player_key, coalesce(p.player_name, p.player_key) AS player, p.inferred_role,
           coalesce(k.kept, 0) AS kept
    FROM core.dim_player p
    LEFT JOIN (SELECT player_key, count(*) FILTER (WHERE is_keeper) AS kept FROM marts.mart_fantasy_points
               WHERE player_key IN ({', '.join('?' * len(keys))}) GROUP BY 1) k ON k.player_key = p.player_key
    WHERE p.player_key IN ({', '.join('?' * len(keys))})
""", [*keys, *keys])
table = pd.DataFrame({"player_key": keys, "team": [team_name[s] for s in (side_a, side_b) for _ in squads[s]]})
table = table.merge(info, on="player_key", how="left").merge(proj, on="player_key", how="left")
table["role"] = np.select([table.kept > 0, table.inferred_role.eq("bowler"), table.inferred_role.eq("all-rounder")],
                          ["WK", "BOWL", "AR"], "BAT")
table["credits"] = 9.0
table["proj"] = table.proj.round(1)

st.subheader("Players")
edited = st.data_editor(
    table[["player", "team", "role", "credits", "proj", "matches"]], hide_index=True, width="stretch",
    key=f"ft_table_{platform.name}_{'-'.join(keys)}",
    column_config={
        "role": st.column_config.SelectboxColumn("role", options=list(ROLES), required=True,
                                                 help="As the platform lists the player"),
        "credits": st.column_config.NumberColumn("credits", min_value=4.0, max_value=12.0, step=0.5,
                                                 help="As the platform prices the player"),
        "proj": st.column_config.NumberColumn("projected points", disabled=True),
        "matches": st.column_config.NumberColumn("T20s (3 yrs)", disabled=True),
        "player": st.column_config.TextColumn(disabled=True), "team": st.column_config.TextColumn(disabled=True),
    })
st.caption("Enter each player's role and credits as the platform shows them: the defaults (role guessed from the "
           "data, 9 credits each) only keep the picks feasible. Projected points: the player's average under this "
           f"platform's points over their last 3 years of T20s, recent matches and {competition} matches weighted "
           "more. Players with fewer than 3 matches have no projection and are never picked. Opposition is not "
           "allowed for: a player who mostly faced associate sides projects a little high (about 7% against "
           "ILT20 level), but adjusting for opposition or level of cricket did not improve picks in backtests "
           "on about 650 matches, so it is left out.")
players = table[["player_key"]].join(edited)
known = players.proj.notna().to_numpy()
players, draws = players[known].reset_index(drop=True), draws[:, known]
if len(players) < 11:
    ui.empty_state("Fewer than 11 players have a projection.")
    st.stop()


@st.cache_data(show_spinner=False, max_entries=8)
def pick_best(players: pd.DataFrame, rules: TeamRules) -> pd.DataFrame:
    return best_team(players, rules)


@st.cache_data(show_spinner=False, max_entries=8)
def pick_gl(players: pd.DataFrame, draws: np.ndarray, rules: TeamRules, n_teams: int) -> list[dict]:
    return grand_league_teams(players, draws, rules, n_teams)


def show(xi: pd.DataFrame, key: str, title: str) -> None:
    xi = xi.assign(label=xi.player + xi.captaincy.map({"C": " (C)", "VC": " (VC)", "": ""}),
                   counted=xi.counted.round(1))
    cols_ = ["player", "team", "role", "credits", "captaincy", "proj", "counted"]
    ui.chart_with_table(charts.ranked_bars(xi, label="label", value="counted", value_fmt=".1f",
                                           hover=["team", "role", "credits"]), xi[cols_], key=key, title=title)
    st.caption(f"Credits {xi.credits.sum():g} of {rules.budget:g} · "
               + " · ".join(f"{(xi.team == s).sum()} {s}" for s in xi.team.unique()) + " · "
               + " · ".join(f"{r} {(xi.role == r).sum()}" for r in ROLES))


with st.spinner("Checking every possible team..."):
    best = pick_best(players, rules)
if best.empty:
    ui.empty_state("No team fits the rules: check the credits, the roles and the team rules.")
    ui.footer()
    st.stop()

st.subheader("Best team: small leagues and head-to-head")
show(best, "ft_best", f"{best.counted.sum():.0f} projected points")
st.caption("The most projected points within the rules, with the two highest projections as captain (x2) and "
           "vice-captain (x1.5). In a backtest on 653 men's T20 matches from 2024–26 scored with Dream11's "
           "points, the 11 highest-projected players averaged 777 points, against 669 for random XIs and 1,175 "
           "for the best XI in hindsight: projections help, but one match is very unpredictable.")

st.subheader("Grand-league teams")
c1, c2 = st.columns([2, 1])
n_teams = c1.slider("Grand-league teams", 1, 10, 5, key="ft_n")
if not c2.button("Build grand-league teams", key="ft_gl", type="primary") and not st.session_state.get("ft_gl_done"):
    st.caption("Takes up to a minute: every possible team is checked in each of the replays below.")
    ui.footer()
    st.stop()
st.session_state["ft_gl_done"] = True
with st.spinner(f"Replaying the players' matches {N_SIMS} times..."):
    gl = pick_gl(players, draws, rules, n_teams)
st.caption(f"Each player's past matches are replayed {N_SIMS} times. A team scores a 'hit' in a replay when it "
           "comes within 10% of the best possible team in that replay, which is what a grand league rewards. "
           "Teams are chosen so that together they hit as many replays as possible, so they differ in captain "
           "and in the players most likely to have a big day. In a backtest on 120 men's T20 matches from 2024–26 "
           "(Dream11 points), the best of five such teams averaged 862 points, against 831 for the five "
           "highest-projected teams, and came within 80% of the best possible score in 21% of matches against 18%. "
           "A modest edge: one team on its own scores less than the best team above, so use these only where "
           "many teams can be entered. Replays are independent per player (a collapse that helps every bowler "
           "on one side is not modelled).")
for i, team in enumerate(gl, 1):
    xi = team["xi"]
    c, vc = xi.player[xi.captaincy == "C"].iloc[0], xi.player[xi.captaincy == "VC"].iloc[0]
    with st.expander(f"Team {i}: C {c}, VC {vc} · hits {100 * team['hit']:.0f}% of replays · "
                     f"with the teams above {100 * team['covered']:.0f}%", expanded=i == 1):
        show(xi, f"ft_gl_{i}", f"Team {i}: {xi.counted.sum():.0f} projected points")
ui.footer()
