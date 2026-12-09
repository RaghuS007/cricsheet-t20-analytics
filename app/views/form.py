"""Form tracker, from mart_player_context (indexes) and the innings marts (raw figures).

1. One player: their last-10-innings index against their career-to-date line, innings by innings
   (strike-rate index batting, economy index bowling; 100 = context average, opposition-adjusted),
   KPIs (last 10, career, expected next 10, raw last-10 figures) and the last 10 innings.
2. In and out of form: active players whose last 10 innings are furthest above / below their
   career index (ranked bars), with the expected next 10 and a full table.
Indexes, not runs or wickets: only scoring rate and economy streaks partly last (cricket.form);
the expected next 10 keeps that share of the gap. Phase and team filters do not apply.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib import charts, data, ui

from cricket.form import CARRY, expected_next, form_lines

N = 10

f = data.current_filters()
ms, mp = f.match_set()
carry = CARRY[f.match_format]

st.title("Form")
st.caption("Is a player in form, and how much of it is likely to last?")
ui.applied_filters_caption(uses={"venue"})

role = st.radio("Role", ["batting", "bowling"], horizontal=True, key="fo_role", format_func=str.capitalize,
                label_visibility="collapsed")
if role == "batting":
    idx_name, num, den = "Strike-rate index", "runs", "er"
else:
    idx_name, num, den = "Economy index", "er", "runs"

INNINGS_SQL = f"""
    SELECT p.player_key, any_value(coalesce(p.player_name, p.player_key)) AS player, p.match_key, p.innings_no,
           any_value(m.start_date) AS start_date, sum(p.balls) AS balls, sum(p.runs) AS runs,
           sum(p.outs) AS outs, sum(p.exp_runs_opp) AS er
    FROM marts.mart_player_context p JOIN marts.mart_match_context m ON m.match_key = p.match_key
    WHERE p.role = ? AND p.match_key IN ({ms}) {{extra}}
    GROUP BY p.player_key, p.match_key, p.innings_no HAVING sum(p.balls) > 0
"""

# --- one player ----------------------------------------------------------------------------
st.subheader("One player")
players = data.query("""
    SELECT player_key,
           player_name || coalesce(' · ' || country, '') || ' · ' ||
             year(first_match_date) || '–' || year(last_match_date) AS label
    FROM core.dim_player WHERE gender = ? ORDER BY n_matches DESC
""", [f.gender])
labels = dict(zip(players.player_key, players.label, strict=True))
pk = st.selectbox("Player", list(labels), index=0 if labels else None, format_func=labels.get, key="fo_player",
                  placeholder="Type a name")
inns = data.query(INNINGS_SQL.format(extra="AND p.player_key = ?") + " ORDER BY start_date, p.match_key, p.innings_no",
                  [role, *mp, pk]) if pk else pd.DataFrame()
if len(inns) < N:
    ui.empty_state(f"Fewer than {N} {role} innings for this player in the selection.")
else:
    lines = form_lines(inns[num], inns[den], N)
    inns["innings"] = range(1, len(inns) + 1)
    inns["date"] = inns.start_date.dt.strftime("%Y-%m-%d")
    inns["last_10"] = lines.last_n.round(1).to_numpy()
    inns["career"] = lines.career.round(1).to_numpy()
    last, career = inns.last_10.iloc[-1], inns.career.iloc[-1]
    long = inns.melt(id_vars=["innings"], value_vars=["last_10", "career"], var_name="line", value_name="index")
    long["line"] = long.line.map({"last_10": f"Last {N} innings", "career": "Career to date"})
    fig = charts.lines(long.dropna(), x="innings", y="index", series="line", ytitle=idx_name, value_fmt=".0f",
                       order=[f"Last {N} innings", "Career to date"], xtitle="Innings (in this selection)")
    fig.update_traces(marker=dict(size=4))
    fig.add_hline(y=100, line_dash="dot", line_color=charts.tokens()["muted"])

    recent = inns.tail(N)
    if role == "batting":
        raw = data.query(f"""
            SELECT strftime(start_date, '%Y-%m-%d') AS date, competition_short_name AS competition, bowling_team_name AS opposition,
                   runs, balls_faced AS balls, is_out AS out, round(strike_rate, 1) AS strike_rate
            FROM marts.mart_batting_innings
            WHERE player_key = ? AND match_key IN ({ms}) AND balls_faced > 0
            ORDER BY start_date DESC, match_key DESC, innings_no DESC LIMIT {N}
        """, [pk, *mp])
        r_outs = recent.outs.sum()
        c_outs = inns.outs.sum()
        raw_kpis = [
            (f"Last {N}: average", ui.fmt(recent.runs.sum() / r_outs if r_outs else None, 1),
             f"Career {ui.fmt(inns.runs.sum() / c_outs if c_outs else None, 1)}. Runs per dismissal; "
             "the least lasting part of form."),
            (f"Last {N}: strike rate", ui.fmt(100 * recent.runs.sum() / recent.balls.sum(), 1),
             f"Career {ui.fmt(100 * inns.runs.sum() / inns.balls.sum(), 1)}"),
        ]
    else:
        raw = data.query(f"""
            SELECT strftime(start_date, '%Y-%m-%d') AS date, competition_short_name AS competition, batting_team_name AS opposition,
                   overs_display AS overs, runs_conceded AS runs, wickets, round(economy, 2) AS economy
            FROM marts.mart_bowling_innings
            WHERE player_key = ? AND match_key IN ({ms}) AND legal_balls > 0
            ORDER BY start_date DESC, match_key DESC, innings_no DESC LIMIT {N}
        """, [pk, *mp])
        raw_kpis = [
            (f"Last {N}: economy", ui.fmt(6 * recent.runs.sum() / recent.balls.sum(), 2),
             f"Career {ui.fmt(6 * inns.runs.sum() / inns.balls.sum(), 2)}. Runs charged per 6 legal balls"),
            (f"Last {N}: wickets", ui.fmt(recent.outs.sum()),
             f"Career {ui.fmt(N * inns.outs.sum() / len(inns), 1)} per {N} innings. Wicket streaks do not last."),
        ]
    ui.kpi_row([
        (f"Last {N}: index", ui.fmt(last, 0), f"{idx_name}. 100 = average for the same competition, season and "
         "phase, adjusted for the opposition" + ("" if role == "batting" else "; higher = cheaper") + "."),
        ("Career: index", ui.fmt(career, 0), f"All {len(inns)} innings in the selection."),
        (f"Expected next {N}", ui.fmt(expected_next(career, last, f.match_format), 0),
         f"Career plus {carry:.0%} of the recent gap: the share of a {N}-innings streak that has lasted."),
        *raw_kpis,
    ])
    ui.chart_with_table(fig, inns[["innings", "date", "runs", "balls", "outs", "last_10", "career"]],
                        key=f"fo_line_{role}", title=f"{idx_name}: last {N} innings against the career line")
    st.markdown(f"**Last {N} innings**")
    st.dataframe(raw, hide_index=True, width="stretch")

# --- in and out of form --------------------------------------------------------------------
st.subheader("In and out of form")
min_inns = st.slider("Minimum innings in the selection", 20, 150, 30, 10, key="fo_min",
                     help=f"Includes the last {N}. Only players with an innings in the latest year of the selection.")
board = data.query(f"""
    WITH i AS ({INNINGS_SQL.format(extra="")}),
    r AS (SELECT *, row_number() OVER (PARTITION BY player_key
                                       ORDER BY start_date DESC, match_key DESC, innings_no DESC) AS rn FROM i)
    SELECT player_key, any_value(player) AS player, count(*) AS innings, strftime(max(start_date), '%Y-%m-%d') AS last_played,
           sum(runs) AS runs, sum(er) AS er, sum(balls) AS balls, sum(outs) AS outs,
           sum(runs) FILTER (WHERE rn <= {N}) AS runs10, sum(er) FILTER (WHERE rn <= {N}) AS er10,
           sum(balls) FILTER (WHERE rn <= {N}) AS balls10, sum(outs) FILTER (WHERE rn <= {N}) AS outs10
    FROM r GROUP BY player_key
    HAVING count(*) >= ? AND max(start_date) >= (SELECT max(start_date) FROM i) - INTERVAL 365 DAY
""", [role, *mp, min_inns])
if board.empty:
    ui.empty_state(f"No active player has {min_inns}+ {role} innings in this selection.")
    ui.footer()
    st.stop()
if role == "batting":
    board["last_10"] = 100 * board.runs10 / board.er10
    board["career"] = 100 * board.runs / board.er
    board["last_10_sr"] = (100 * board.runs10 / board.balls10).round(1)
    extra = ["last_10_sr", "runs10", "outs10"]
else:
    board["last_10"] = 100 * board.er10 / board.runs10
    board["career"] = 100 * board.er / board.runs
    board["last_10_economy"] = (6 * board.runs10 / board.balls10).round(2)
    extra = ["last_10_economy", "outs10"]
board["gap"] = (board.last_10 - board.career).round(1)
board["expected_next_10"] = expected_next(board.career, board.last_10, f.match_format).round(1)
board[["last_10", "career"]] = board[["last_10", "career"]].round(1)
names = {"runs10": "last_10_runs", "outs10": "last_10_outs" if role == "batting" else "last_10_wickets"}
board = board.rename(columns=names)
extra = [names.get(c, c) for c in extra]
cols = ["player", "innings", "last_played", "gap", "last_10", "career", "expected_next_10", *extra]
c1, c2 = st.columns(2)
for col, sign, title in ((c1, 1, "In form"), (c2, -1, "Out of form")):
    d = board.assign(points=sign * board.gap).sort_values("points", ascending=False).head(12)
    with col:
        ui.chart_with_table(charts.ranked_bars(d, label="player", value="points", value_fmt=".0f",
                                               hover=["last_10", "career", "expected_next_10"]),
                            d[cols], key=f"fo_{role}_{sign}",
                            title=f"{title}: last {N} innings against career, index points")
st.caption(f"Index points between the last {N} innings and the career, both against the context average. "
           f"Historically about {carry:.0%} of that gap lasts into the next {N} innings, so the expected next "
           f"{N} sits close to the career line: a hot streak is mostly noise on top of a player's real level. "
           "Runs per dismissal and wickets are not ranked: streaks in them barely last at all.")

st.subheader("All active players")
st.dataframe(board.sort_values("gap", ascending=False)[cols], hide_index=True, width="stretch")
ui.footer()
