"""Scouting board: uncapped (or any) players ranked on context-adjusted, regressed indexes.

From mart_player_context (opposition-adjusted expectations) and mart_player_career. Batting: strike-rate
index; bowling: economy index; both regressed toward 100 by 100 balls of average play
(cricket.scouting). A page-level phase picker replaces the sidebar's; other sidebar filters apply
(team = the player's own team). Pool: uncapped only, not yet in the IPL, debut season, role.
"Players like X": nearest players in the pool on phase shares and per-phase indexes.
What carries over from the Syed Mushtaq Ali Trophy to the IPL (players with 120+ balls in both):
strike-rate index 0.33 (death overs 0.59, 20 players), economy index 0.32 (powerplay 0.30, death
0.05), wickets 0.06. So the board ranks on strike rate and economy, not wickets.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib import charts, data, ui

from cricket.scouting import regressed_index, similar

PHASES = {"all": "All phases", "powerplay": "Powerplay", "middle": "Middle", "death": "Death"}
K_BALLS = 100

f = data.current_filters()
ms, mp = f.match_set()

st.title("Scouting")
st.caption("Find players who outperform their context, for auctions and scouting. Indexes compare every ball "
           "with the average for its competition, season, phase and opposition (100 = average).")
ui.applied_filters_caption(uses={"team", "venue"})
if not f.has_phases:
    ui.empty_state("Scouting works on phases, which Test cricket does not have. Pick T20 or ODI in the sidebar.")
    st.stop()

c1, c2, c3 = st.columns(3)
role = c1.radio("Role", ["batting", "bowling"], horizontal=True, key="sc_role", format_func=str.capitalize,
                label_visibility="collapsed")
phase = c2.selectbox("Phase", list(PHASES), format_func=PHASES.get, key="sc_phase")
min_b = c3.slider("Minimum balls", 30, 2000, 240 if phase == "all" else 60, 30, key=f"sc_min_{phase}",
                  help="Players face few balls in one phase (a busy domestic finisher may face ~100 death-overs "
                       "balls in five seasons), so single phases start at 60.")
c1, c2, c3 = st.columns(3)
uncapped = c1.toggle("Uncapped only", value=True, key="sc_uncapped",
                     help="No international match in the data. Cricsheet withholds Afghanistan men's matches, so "
                          "players recorded as Afghan count as capped; a few Afghan internationals with no country "
                          "on record (e.g. Noor Ahmad, Rahmanullah Gurbaz) still show as uncapped.")
no_ipl = c2.toggle("Not yet in the IPL", value=False, key="sc_no_ipl")

team_sql = "AND franchise_name = ?" if f.franchise else ""
by_phase = data.query(f"""
    SELECT player_key, phase, sum(balls) AS balls, sum(runs) AS runs, sum(outs) AS outs,
           sum(exp_runs_opp) AS er, sum(exp_outs_opp) AS eo,
           string_agg(DISTINCT competition_short_name, ', ') AS comps
    FROM marts.mart_player_context
    WHERE role = ? AND match_key IN ({ms}) {team_sql}
    GROUP BY player_key, phase
""", [role, *mp, *([f.franchise] if f.franchise else [])])
career = data.query("SELECT * FROM marts.mart_player_career WHERE gender = ?", [f.gender]).set_index("player_key")
if by_phase.empty:
    ui.empty_state()
    st.stop()

lo_season, hi_season = int(career.first_season.min()), int(career.last_season.max())
debut = c3.slider("Debut season from", lo_season, hi_season, lo_season, key="sc_debut",
                  help="First season in the data, any format: a proxy for career stage. Birth years are known for "
                       "only a few players, so age is shown where known but not filtered on.")
roles = st.multiselect("Player role", ["batter", "wicket-keeper", "all-rounder", "bowler"],
                       default=["batter", "wicket-keeper", "all-rounder"] if role == "batting"
                       else ["all-rounder", "bowler"], key=f"sc_roles_{role}",
                       help="Inferred from each player's balls faced and bowled, or the team IPL database.")

sel = by_phase if phase == "all" else by_phase[by_phase.phase == phase]
board = sel.groupby("player_key").agg(balls=("balls", "sum"), runs=("runs", "sum"), outs=("outs", "sum"),
                                      er=("er", "sum"), eo=("eo", "sum"),
                                      comps=("comps", lambda s: ", ".join(sorted(set(", ".join(s).split(", "))))))
board = board.join(career, how="inner")


def in_pool(df: pd.DataFrame) -> pd.Series:
    keep = (df.first_season >= debut) & df.role.isin(roles or ["batter", "wicket-keeper", "all-rounder", "bowler"])
    if uncapped:
        keep &= ~df.is_capped
    if no_ipl:
        keep &= df.ipl_matches == 0
    return keep


board["age"] = (hi_season - board.birth_year).astype("Int64")
if role == "batting":
    board["index"] = regressed_index(board.runs, board.er, board.balls, K_BALLS).round(0)
    board["raw_index"] = (100 * board.runs / board.er).round(0)
    board["strike_rate"] = (100 * board.runs / board.balls).round(1)
    board["average"] = (board.runs / board.outs.where(board.outs > 0)).round(1)
    extra, title = ["strike_rate", "average"], "Strike-rate index"
else:
    board["index"] = regressed_index(board.runs, board.er, board.balls, K_BALLS, higher_is_better=False).round(0)
    board["raw_index"] = (100 * board.er / board.runs).round(0)
    board["economy"] = (6 * board.runs / board.balls).round(2)
    board["wickets_above_avg"] = (board.outs - board.eo).round(1)
    extra, title = ["economy", "outs", "wickets_above_avg"], "Economy index"
board["player"] = board.player_name.fillna(pd.Series(board.index, index=board.index))
cols = ["player", "index", "raw_index", "balls", *extra, "role", "latest_team", "first_season", "age",
        "ipl_matches", "comps"]
pool = board[in_pool(board) & (board.balls >= min_b)].sort_values("index", ascending=False)
if pool.age.isna().all():           # birth years are rare: drop the column when nobody has one
    cols.remove("age")

st.subheader(f"{title}, {PHASES[phase].lower()} ({min_b}+ balls)")
if pool.empty:
    ui.empty_state("Nobody in the pool has enough balls. Lower the minimum, widen the seasons or turn off "
                   "\"Uncapped only\".")
else:
    top = pool.head(15)
    ui.chart_with_table(charts.ranked_bars(top, label="player", value="index",
                                           hover=["raw_index", "balls", "latest_team"]),
                        top[cols], key=f"sc_board_{role}")
    st.markdown(f"**Everyone in the pool ({len(pool)})**")
    st.dataframe(pool[cols], hide_index=True, width="stretch")
note = ("Death-overs economy and wickets barely carry over from the Syed Mushtaq Ali Trophy to the IPL "
        "(correlations 0.05 and 0.06), so judge bowlers on economy across phases and treat death-overs "
        "bowling numbers with care." if role == "bowling" else
        "Strike-rate index carries over from the Syed Mushtaq Ali Trophy to the IPL (correlation 0.33 overall, "
        "0.59 at the death from 20 players).")
st.caption(f"Index: regressed toward 100 by {K_BALLS} balls of average play, so short hot streaks don't top the "
           f"list; raw_index is unregressed. Adjusted for competition, season, phase and opposition. {note} "
           "Pick competitions (e.g. SMAT) in the sidebar to scout one league; Cricsheet covers only part of some "
           "domestic seasons (e.g. 8 SMAT matches in 2024), so check the balls column.")

st.subheader("Players like…")
prof_src = by_phase.groupby("player_key").balls.sum()
refs = career.loc[career.index.intersection(prof_src[prof_src >= min_b].index)]
refs = refs.assign(balls=prof_src).sort_values("balls", ascending=False)
ref = st.selectbox("Reference player (any player in the selection)", list(refs.index), index=None,
                   format_func=lambda k: str(refs.player_name[k] or k), key=f"sc_ref_{role}",
                   placeholder="Pick a player, e.g. a star you want a cheaper version of")
if ref is not None:
    tot = by_phase.groupby("player_key").balls.sum()
    w = by_phase[by_phase.player_key.isin(tot[tot >= min_b].index)].copy()
    w["share"] = w.balls / w.player_key.map(tot)
    w["idx"] = regressed_index(w.runs, w.er, w.balls, K_BALLS, higher_is_better=(role == "batting"))
    w["out_idx"] = regressed_index(w.outs, w.eo, w.balls, K_BALLS, higher_is_better=(role == "bowling"))
    prof = w.pivot(index="player_key", columns="phase", values=["share", "idx", "out_idx"])
    prof.columns = [f"{a}_{b}" for a, b in prof.columns]
    prof[[c for c in prof if c.startswith("share_")]] = prof[[c for c in prof if c.startswith("share_")]].fillna(0)
    cand = board[in_pool(board)].index
    near = similar(prof, ref, cand, n=10)
    if near.empty:
        ui.empty_state("No players in the pool to compare with.")
    else:
        out = board.loc[near.index, cols].assign(distance=near.round(2).values)
        st.dataframe(out[["player", "distance", *cols[1:]]], hide_index=True, width="stretch")
        st.caption(f"Nearest to {refs.player_name[ref]} in the pool above, on the share of balls in each phase and, "
                   "per phase, the regressed run index and dismissal index (all standardised). Smaller distance = "
                   "more alike; the board's index columns show whether they are as good.")
ui.footer()
