"""Match Centre: one match in detail.

Pick a match (sidebar filters + an optional team). Score tiles and result; cumulative score by
over with wickets (worm); runs per over (limited overs); the chasing side's win probability
through the chase, its biggest swings, and each player's win probability added (T20 and one-day
chases only, from mart_chase_wp); scorecards.
Win probability is a state-only model (runs needed, balls left, wickets in hand): see
src/cricket/winprob.py. There is none for the first innings or multi-day matches.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Match Centre")
teams = data.query(f"""
    SELECT franchise_name, count(*) AS n FROM marts.mart_team_match WHERE match_key IN ({ms})
    GROUP BY 1 ORDER BY n DESC, 1
""", mp).franchise_name.tolist()
c1, c2 = st.columns([1, 2])
team = c1.selectbox("Team", teams, index=teams.index(f.franchise) if f.franchise in teams else None,
                    key="mc_team", placeholder="All teams")
team_sql = "AND dm.match_key IN (SELECT match_key FROM marts.mart_team_match WHERE franchise_name = ?)" if team else ""
matches = data.query(f"""
    SELECT dm.match_key, strftime(dm.start_date, '%d %b %Y') || ' · ' || ctx.competition_short_name || ' · '
             || dm.team1_name || ' v ' || dm.team2_name AS label
    FROM core.dim_match dm JOIN marts.mart_match_context ctx USING (match_key)
    WHERE dm.match_key IN ({ms}) {team_sql}
    ORDER BY dm.start_date DESC, dm.match_key LIMIT 2000
""", [*mp, *([team] if team else [])])
if matches.empty:
    ui.empty_state()
    st.stop()
labels = dict(zip(matches.match_key, matches.label, strict=True))
mk = c2.selectbox("Match (most recent first)", list(labels), format_func=labels.get, key="mc_match")
ui.applied_filters_caption(uses={"team", "venue"})

m = data.scalar_row("""
    SELECT dm.*, ctx.venue_name, ctx.venue_city, ctx.competition_name
    FROM core.dim_match dm JOIN marts.mart_match_context ctx USING (match_key) WHERE dm.match_key = ?
""", [mk])
inns = data.query("""
    SELECT fi.innings_no, t.team_name AS team, fi.runs, fi.wickets, fi.overs_display, fi.is_super_over
    FROM core.fact_innings fi JOIN core.dim_team t ON t.team_key = fi.batting_team_key
    WHERE fi.match_key = ? ORDER BY fi.innings_no
""", [mk])
multi_day = m.get("scheduled_overs") is None or pd.isna(m.get("scheduled_overs"))

# --- header ---------------------------------------------------------------------------------
with st.container(border=True):
    st.markdown(f"### {m['team1_name']} v {m['team2_name']}  \n**{m.get('result_text') or 'Result not recorded'}**")
    bits = [f"{m['start_date']:%d %b %Y}", m["competition_name"],
            f"{m['venue_name']}" + (f", {m['venue_city']}" if m.get("venue_city") else "")]
    if m.get("toss_winner_name"):
        bits.append(f"Toss: {m['toss_winner_name']}, chose to {m['toss_decision']}")
    if m.get("player_of_match_names"):
        pom = m["player_of_match_names"]
        bits.append("Player of the match: " + (", ".join(pom) if not isinstance(pom, str) else pom))
    st.caption(" · ".join(str(b) for b in bits))
reg = inns[~inns.is_super_over]
if not reg.empty:
    ui.kpi_row([(f"{r.team}" + (f" ({'1st' if r.innings_no <= 2 else '2nd'} inns)" if multi_day else ""),
                 f"{int(r.runs)}/{int(r.wickets)}" + ("" if multi_day else f" ({r.overs_display} ov)"),
                 None) for r in reg.itertuples()])

# --- worm and runs per over -------------------------------------------------------------------
dl = data.query("""
    SELECT fd.innings_no, t.team_name AS team, fd.over_number, fd.legal_ball_in_innings, fd.runs_total,
           fd.n_dismissals, po.player_name AS out_name, fd.dismissal_kind, fi.balls_per_over AS bpo
    FROM core.fact_delivery fd
    JOIN core.fact_innings fi USING (match_key, innings_no)
    JOIN core.dim_team t ON t.team_key = fd.batting_team_key
    LEFT JOIN core.dim_player po ON po.player_key = fd.player_out_key
    WHERE fd.match_key = ? AND NOT fd.is_super_over
    ORDER BY fd.innings_no, fd.over_number, fd.delivery_seq
""", [mk])
if dl.empty:
    ui.empty_state("No ball-by-ball data for this match (abandoned before a ball was bowled?).")
    st.stop()
dl["score"] = dl.groupby("innings_no").runs_total.cumsum()
dl["overs"] = dl.legal_ball_in_innings / dl.bpo
dl["is_wicket"] = dl.n_dismissals > 0
dl["wicket_text"] = dl.out_name.fillna("") + " (" + dl.dismissal_kind.fillna("") + ")"
dl["innings_label"] = dl.team + (dl.innings_no.map(lambda i: " (1st inns)" if i <= 2 else " (2nd inns)")
                                 if multi_day else "")
starts = dl.groupby("innings_no", as_index=False).first().assign(overs=0.0, score=0, is_wicket=False)
worm = pd.concat([starts, dl]).sort_values(["innings_no", "overs", "score"], kind="stable")
order = list(dict.fromkeys(dl.innings_label))
ui.chart_with_table(charts.worm(worm, order=order),
                    dl[["innings_label", "over_number", "score", "is_wicket", "wicket_text"]][dl.is_wicket],
                    key="mc_worm", title="Score by over (hollow markers = wickets)")
if not multi_day:
    per_over = dl.groupby(["innings_label", "over_number"], as_index=False).agg(
        runs=("runs_total", "sum"), wickets=("n_dismissals", "sum"))
    cmap = {lab: charts.tokens()["series"][i % 2] for i, lab in enumerate(order)}
    ui.chart_with_table(charts.grouped_bars(per_over, x="over_number", y="runs", series="innings_label",
                                            ytitle="Runs in the over", color_map=cmap, order=order,
                                            value_fmt=",.0f"),
                        per_over, key="mc_overs", title="Runs per over")

# --- win probability in the chase -------------------------------------------------------------
st.subheader("Win probability in the chase")
if multi_day:
    st.info("Win probability covers T20 and one-day chases only.", icon=":material/info:")
else:
    wp = data.query("""
        SELECT s.over_number, s.legal_ball_in_innings, s.runs_total, s.n_dismissals, s.dismissal_kind,
               s.runs_needed_after, s.balls_left_after, s.balls_available, s.batter_key, s.bowler_key,
               bp.player_name AS batter, wp_.player_name AS bowler, po.player_name AS out_name,
               w.wp_before, w.wp_after
        FROM marts.mart_chase_state s
        JOIN marts.mart_chase_wp w USING (delivery_key)
        LEFT JOIN core.dim_player bp ON bp.player_key = s.batter_key
        LEFT JOIN core.dim_player wp_ ON wp_.player_key = s.bowler_key
        LEFT JOIN core.dim_player po ON po.player_key = s.player_out_key
        WHERE s.match_key = ? ORDER BY s.over_number, s.delivery_seq
    """, [mk])
    if wp.empty or wp.wp_after.isna().all():
        st.info("No win probability for this match: it had no chase with a target, or there are too few "
                "completed chases in this format and gender to fit the model.", icon=":material/info:")
    else:
        bpo = int(m["balls_per_over"])
        chasing = reg.team.iloc[1] if len(reg) > 1 else ""
        chasings = chasing + ("'" if chasing.endswith("s") else "'s")  # possessive
        wp["overs"] = wp.legal_ball_in_innings / bpo
        wp["is_wicket"] = wp.n_dismissals > 0
        wp["ball"] = (wp.over_number - 1).astype(int).astype(str) + "." + (
            wp.legal_ball_in_innings - (wp.over_number - 1) * bpo).clip(lower=0).astype(int).astype(str)
        wp["what"] = [f"OUT: {o} ({k})" if w_ else f"{int(r)} run{'s' if r != 1 else ''}"
                      for o, k, w_, r in zip(wp.out_name, wp.dismissal_kind, wp.is_wicket, wp.runs_total, strict=True)]
        wp["label"] = wp.ball + " " + wp.bowler.fillna("?") + " to " + wp.batter.fillna("?") + ": " + wp.what
        wp["change"] = 100 * (wp.wp_after - wp.wp_before)
        line = pd.concat([pd.DataFrame({"overs": [0.0], "wp": [100 * wp.wp_before.iloc[0]], "is_wicket": [False],
                                        "label": ["Start of the chase"]}),
                          wp.assign(wp=100 * wp.wp_after)[["overs", "wp", "is_wicket", "label"]]])
        ui.kpi_row([
            ("Chance at the start", ui.fmt(100 * wp.wp_before.iloc[0], 0, "%"),
             f"{chasings} chance of winning before the first ball of the chase"),
            ("Lowest point", ui.fmt(100 * wp.wp_after.min(), 0, "%"), None),
            ("Highest point", ui.fmt(100 * wp.wp_after.max(), 0, "%"), None),
            ("Biggest single-ball swing", ui.fmt(wp.change.abs().max(), 0, " pts"), None),
        ])
        ui.chart_with_table(charts.win_probability(line, team=chasing), line, key="mc_wp",
                            title=f"{chasings} chance of winning, ball by ball")

        st.markdown("**Biggest swings**")
        moments = wp.sort_values("change", key=abs, ascending=False).head(6)
        st.dataframe(moments.assign(before=(100 * moments.wp_before).round(0),
                                    after=(100 * moments.wp_after).round(0),
                                    change=moments.change.round(1))[["label", "before", "after", "change"]],
                     hide_index=True, width="stretch",
                     column_config={"label": "Ball", "before": "Win % before", "after": "Win % after",
                                    "change": "Change (pts)"})
        fielding = reg.team.iloc[0]
        bat = wp.groupby("batter", as_index=False).change.sum().assign(team=chasing)
        bowl = wp.groupby("bowler", as_index=False).change.sum().rename(columns={"bowler": "batter"})
        bowl = bowl.assign(change=-bowl.change, team=fielding)
        impact = pd.concat([bat, bowl], ignore_index=True).rename(columns={"batter": "player", "change": "points"})
        impact["points"] = impact.points.round(1)
        impact = impact.sort_values("points", key=abs, ascending=False).head(10)
        tk = charts.tokens()["series"]
        ui.chart_with_table(charts.diverging_bars(impact, label="player", value="points", series="team",
                                                  color_map={fielding: tk[0], chasing: tk[1]}),
                            impact, key="mc_wpa", title="Win probability added (points)",
                            caption="Each ball's change goes to the batter on strike (for the chasing side) "
                                    "and the bowler (for the fielding side). Right = helped their own team.")
        st.caption("A state-only model: runs needed, balls left and wickets in hand, fitted on past chases in "
                   "this format and gender. It knows nothing about the teams, players or ground. "
                   + ("Women's estimates are less reliable: up to 10–16 points off in the middle of the range "
                      "on held-out seasons." if m["gender"] == "female" else
                      "On held-out seasons it was within about 5 points of actual win rates."))

# --- scorecards --------------------------------------------------------------------------------
st.subheader("Scorecards")
if not reg.empty:
    tabs = st.tabs([f"{r.team}" + (f" ({'1st' if r.innings_no <= 2 else '2nd'} inns)" if multi_day else "")
                    for r in reg.itertuples()])
    for tab, r in zip(tabs, reg.itertuples(), strict=True):
        with tab:
            bat = data.query("""
                SELECT b.player_name AS "Batter",
                       CASE WHEN b.is_out THEN b.dismissal_kind || coalesce(' (b ' || bw.player_name || ')', '')
                            ELSE 'not out' END AS "How out",
                       b.runs AS "R", b.balls_faced AS "B", b.fours AS "4s", b.sixes AS "6s",
                       round(b.strike_rate, 1) AS "SR"
                FROM marts.mart_batting_innings b
                LEFT JOIN core.dim_player bw ON bw.player_key = b.dismissed_by_bowler_key
                WHERE b.match_key = ? AND b.innings_no = ? ORDER BY b.batting_position
            """, [mk, r.innings_no])
            bowl = data.query("""
                SELECT player_name AS "Bowler", overs_display AS "O", maidens AS "M", runs_conceded AS "R",
                       wickets AS "W", round(economy, 2) AS "Econ"
                FROM marts.mart_bowling_innings WHERE match_key = ? AND innings_no = ?
                ORDER BY wickets DESC, runs_conceded
            """, [mk, r.innings_no])
            st.dataframe(bat, hide_index=True, width="stretch")
            st.dataframe(bowl, hide_index=True, width="stretch")
ui.footer()
