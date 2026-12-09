"""Player Profile.

Profile card (demographics + provenance), batting and bowling KPI rows, runs by season
(columns), context-adjusted KPIs (runs above average, indexes), strike rate and economy by phase (fixed phase colours, labelled bars), dismissal
types (ranked bars), record vs pace/spin (needs enrichment), starting an innings (entry over and
wickets down; strike rate and balls per dismissal by balls faced), best batting partners (ranked bars),
recent innings (table).
Phase filter applies to phase charts only; career KPIs use all phases.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Player Profile")

players = data.query("""
    SELECT player_key,
           player_name || coalesce(' · ' || country, '') || ' · ' ||
             year(first_match_date) || '–' || year(last_match_date) AS label,
           n_matches
    FROM core.dim_player WHERE gender = ? ORDER BY n_matches DESC
""", [f.gender])
labels = dict(zip(players.player_key, players.label, strict=True))
default_key = next(iter(labels), None)
pk = st.selectbox("Player", list(labels), index=0 if default_key else None,
                  format_func=labels.get, key="pl_player", placeholder="Type a name")
ui.applied_filters_caption(uses={"venue", "phase"})
if pk is None:
    st.stop()

p = data.scalar_row("SELECT * FROM core.dim_player WHERE player_key = ?", [pk])

# --- profile card -------------------------------------------------------------------------
with st.container(border=True):
    subtitle = p.get("full_name") or (p.get("unique_name") if p.get("unique_name") != p["player_name"] else None)
    st.markdown(f"### {p['player_name']}" + (f"  \n{subtitle}" if subtitle and subtitle != p["player_name"] else ""))
    dob = p.get("date_of_birth")
    cols = st.columns(5)
    cols[0].markdown(f"**Country**  \n{p.get('country') or '–'}")
    cols[1].markdown(f"**Role**  \n{(p.get('playing_role_detail') or p.get('playing_role') or '–').capitalize()}"
                     + (" *(inferred from match data)*" if p.get("playing_role_source") == "inferred" else ""))
    cols[2].markdown(f"**Bats**  \n{(p.get('batting_hand') or '–').capitalize()}"
                     + ("-handed" if p.get("batting_hand") else ""))
    cols[3].markdown(f"**Bowls**  \n{p.get('bowling_style') or '–'}")
    cols[4].markdown(f"**Born**  \n{dob.strftime('%d %b %Y') if dob is not None and str(dob) != 'NaT' else (int(p['birth_year']) if p.get('birth_year') == p.get('birth_year') and p.get('birth_year') else '–')}")
    links = []
    if p.get("wikidata_qid"):
        links.append(f"[Wikidata](https://www.wikidata.org/wiki/{p['wikidata_qid']})")
    if p.get("wikipedia_url"):
        links.append(f"[Wikipedia]({p['wikipedia_url']})")
    meta = f"{int(p['n_matches'])} matches · {p['first_match_date']:%b %Y} – {p['last_match_date']:%b %Y}"
    if pd.notna(p.get("team_db_player_id")):
        meta += " · details: team IPL database"
    if p.get("enrichment_method"):
        meta += f" · identity: {p['enrichment_method']} ({p['enrichment_confidence']:.2f})"
    elif not data.is_enriched():
        meta += " · demographics not enriched yet (run `cricket enrich`)"
    st.caption(meta + (" · " + " · ".join(links) if links else ""))

# --- captaincy (team IPL database: IPL 2008-2022 only) ----------------------------------------
cap = data.scalar_row(f"""
    SELECT count(*) AS led, count(*) FILTER (WHERE is_win) AS won, count(*) FILTER (WHERE is_loss) AS lost,
           100.0 * count(*) FILTER (WHERE is_win) / nullif(count(*) FILTER (WHERE is_win OR is_loss), 0) AS win_pct
    FROM marts.mart_team_match
    WHERE captain_key = ? AND match_key IN ({ms})
""", [pk, *mp])
kept = data.scalar_row(f"SELECT count(*) AS n FROM marts.mart_team_match WHERE keeper_key = ? AND match_key IN ({ms})",
                       [pk, *mp])
if cap.get("led") or kept.get("n"):
    st.subheader("Captaincy & keeping")
    ui.kpi_row([
        ("Matches as captain", ui.fmt(cap.get("led")), None),
        ("Won / lost", f"{ui.fmt(cap.get('won'))} / {ui.fmt(cap.get('lost'))}", "Super-over wins count as wins"),
        ("Win % as captain", ui.fmt(cap.get("win_pct"), 1, "%"), "Of matches with a winner"),
        ("Matches as wicket-keeper", ui.fmt(kept.get("n")), None),
    ])
    st.caption("From the team IPL database: IPL 2008–2022 only (915 of 950 matches); other competitions "
               "and seasons are not covered.")



def context_kpis(role: str) -> None:
    """Runs and outs against the average for the same balls' competition, season and phase."""
    c = data.scalar_row(f"""
        SELECT sum(runs) AS runs, sum(outs) AS outs, sum(exp_runs_opp) AS er, sum(exp_outs_opp) AS eo
        FROM marts.mart_player_context WHERE player_key = ? AND role = ? AND match_key IN ({ms})
    """, [pk, role, *mp])
    if not c.get("er"):
        return
    ctx = ("Against the average for the same balls' competition, season and phase (all phases here), "
           "adjusted for the opposition faced. ")
    if role == "batting":
        avg_idx = (c["runs"] / c["outs"]) / (c["er"] / c["eo"]) * 100 if c["outs"] and c["eo"] else None
        items = [("Runs above average", ui.fmt(c["runs"] - c["er"], 0), ctx + "Runs off the bat minus expected."),
                 ("Strike-rate index", ui.fmt(100 * c["runs"] / c["er"], 0), ctx + "100 = average pace."),
                 ("Average index", ui.fmt(avg_idx, 0), ctx + "Runs per dismissal vs the context's; 100 = average.")]
    else:
        items = [("Runs saved", ui.fmt(c["er"] - c["runs"], 0), ctx + "Expected runs conceded minus actual."),
                 ("Economy index", ui.fmt(100 * c["er"] / c["runs"] if c["runs"] else None, 0),
                  ctx + "100 = average, higher = cheaper."),
                 ("Wickets above average", ui.fmt(c["outs"] - c["eo"], 1), ctx + "Bowler-credited wickets.")]
    ui.kpi_row(items)


# --- batting --------------------------------------------------------------------------------
bat = data.scalar_row(f"""
    SELECT count(*) AS inns, sum(runs) AS runs, sum(balls_faced) AS balls,
           count(*) FILTER (WHERE is_out) AS outs, max(runs) AS hs,
           count(*) FILTER (WHERE is_fifty) AS fifties, count(*) FILTER (WHERE is_hundred) AS hundreds,
           sum(fours) AS fours, sum(sixes) AS sixes
    FROM marts.mart_batting_innings
    WHERE player_key = ? AND match_key IN ({ms})
""", [pk, *mp])
if bat.get("inns"):
    st.subheader("Batting")
    ui.kpi_row([
        ("Innings", ui.fmt(bat["inns"]), None),
        ("Runs", ui.fmt(bat["runs"]), None),
        ("Average", ui.fmt(bat["runs"] / bat["outs"] if bat["outs"] else None, 2),
         "Runs per dismissal; retired hurt is not out"),
        ("Strike rate", ui.fmt(100 * bat["runs"] / bat["balls"] if bat["balls"] else None, 1),
         "Runs per 100 balls faced (wides excluded)"),
        ("50s / 100s", f"{ui.fmt(bat['fifties'])} / {ui.fmt(bat['hundreds'])}", None),
        ("High score", ui.fmt(bat["hs"]), None),
    ])
    context_kpis("batting")
    c1, c2 = st.columns(2)
    season = data.query(f"""
        SELECT season_start_year AS season, sum(runs) AS runs, count(*) AS innings,
               round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate
        FROM marts.mart_batting_innings WHERE player_key = ? AND match_key IN ({ms})
        GROUP BY 1 ORDER BY 1
    """, [pk, *mp])
    with c1:
        ui.chart_with_table(charts.columns(season, x="season", y="runs", ytitle="Runs"), season,
                            key="pl_bat_season", title="Runs by season")
    phase_sql, phase_params = f.phase_sql()
    bphase = data.query(f"""
        SELECT phase, sum(runs) AS runs, sum(balls_faced) AS balls, sum(dismissals) AS outs,
               round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate,
               round(100.0 * sum(fours + sixes) / nullif(sum(balls_faced), 0), 1) AS boundary_pct,
               round(100.0 * sum(dot_balls) / nullif(sum(balls_faced), 0), 1) AS dot_pct
        FROM marts.mart_batting_phase
        WHERE player_key = ? AND match_key IN ({ms}) AND {phase_sql}
        GROUP BY 1
    """, [pk, *mp, *phase_params])
    with c2:
        if f.has_phases:
            ui.chart_with_table(charts.phase_bars(bphase, y="strike_rate", ytitle="Strike rate"), bphase,
                                key="pl_bat_phase", title="Strike rate by phase")
        else:
            ui.chart_with_table(charts.lines(season, x="season", y="strike_rate", ytitle="Strike rate",
                                             value_fmt=".1f"),
                                season, key="pl_bat_sr_season", title="Strike rate by season")

    c1, c2 = st.columns(2)
    dism = data.query(f"""
        SELECT dismissal_kind AS how_out, count(*) AS dismissals
        FROM marts.mart_batting_innings
        WHERE player_key = ? AND is_out AND match_key IN ({ms}) GROUP BY 1
    """, [pk, *mp])
    with c1:
        if not dism.empty:
            ui.chart_with_table(charts.ranked_bars(dism, label="how_out", value="dismissals"), dism,
                                key="pl_dism", title="How dismissed")
    styles = data.query(f"""
        SELECT coalesce(bp.bowling_type, 'unknown') AS bowling_type,
               sum(fd.runs_batter) AS runs, count(*) FILTER (WHERE fd.is_ball_faced) AS balls,
               count(*) FILTER (WHERE fd.is_striker_dismissed AND fd.n_bowler_wickets > 0) AS dismissals,
               round(100.0 * sum(fd.runs_batter) / nullif(count(*) FILTER (WHERE fd.is_ball_faced), 0), 1) AS strike_rate
        FROM core.fact_delivery fd
        LEFT JOIN core.dim_player bp ON bp.player_key = fd.bowler_key
        WHERE fd.batter_key = ? AND fd.match_key IN ({ms}) AND NOT fd.is_super_over
        GROUP BY 1 ORDER BY balls DESC
    """, [pk, *mp])
    with c2:
        if data.is_enriched():
            ui.chart_with_table(charts.ranked_bars(styles, label="bowling_type", value="strike_rate",
                                                   value_fmt=".1f", hover=["balls", "dismissals"]),
                                styles, key="pl_styles", title="Strike rate vs pace / spin")
        else:
            st.info("Pace vs spin needs bowler styles. Run `cricket enrich`, then transform and publish.",
                    icon=":material/info:")

    # --- starting an innings: when they come in, and how they score as the innings goes on ---
    st.subheader("Starting an innings")
    tempo = data.query(f"""
        SELECT stage, sum(balls_faced) AS balls, sum(runs) AS runs, sum(dismissals) AS dismissals,
               round(100.0 * sum(runs) / nullif(sum(balls_faced), 0), 1) AS strike_rate,
               round(sum(balls_faced) / nullif(sum(dismissals), 0), 1) AS balls_per_dismissal
        FROM marts.mart_batting_tempo WHERE player_key = ? AND match_key IN ({ms})
        GROUP BY stage, stage_no ORDER BY stage_no
    """, [pk, *mp])
    entry = data.scalar_row(f"""
        SELECT median(entry_over) AS over, avg(entry_wickets_down) AS wkts
        FROM marts.mart_batting_innings WHERE player_key = ? AND match_key IN ({ms})
    """, [pk, *mp])
    first10 = tempo[tempo.stage == "1-10"]
    later = tempo[tempo.stage.isin(["31-50", "51+"])]
    ui.kpi_row([
        ("Usually comes in", f"Over {ui.fmt(entry.get('over'))}" if f.has_phases else "–",
         "Median over of the first ball they were at the crease for"),
        ("Wickets down on arrival", ui.fmt(entry.get("wkts"), 1), "Average; retired hurt is not a wicket"),
        ("SR, first 10 balls", ui.fmt(100 * first10.runs.sum() / first10.balls.sum() if first10.balls.sum() else None, 1),
         "Strike rate on the first 10 balls of their innings"),
        ("SR after 30 balls", ui.fmt(100 * later.runs.sum() / later.balls.sum() if later.balls.sum() else None, 1),
         "Strike rate from their 31st ball on"),
        ("Balls per dismissal, first 10", ui.fmt(first10.balls.sum() / first10.dismissals.sum()
                                                 if first10.dismissals.sum() else None, 1),
         "Lower = more vulnerable early. Fair to finishers, unlike '% out within 10 balls'"),
    ])
    c1, c2 = st.columns(2)
    with c1:
        ui.chart_with_table(charts.columns(tempo, x="stage", y="strike_rate", ytitle="Strike rate",
                                           value_fmt=".1f", xtitle="Balls faced in the innings"),
                            tempo, key="pl_tempo_sr", title="Strike rate as the innings goes on")
    with c2:
        outs = tempo.dropna(subset=["balls_per_dismissal"])
        ui.chart_with_table(charts.columns(outs, x="stage", y="balls_per_dismissal", ytitle="Balls per dismissal",
                                           value_fmt=".1f", xtitle="Balls faced in the innings"),
                            outs, key="pl_tempo_bpd", title="Balls per dismissal (lower = more vulnerable)")
    arrive = data.query(f"""
        SELECT entry_over, entry_wickets_down, count(*) AS innings
        FROM marts.mart_batting_innings WHERE player_key = ? AND match_key IN ({ms}) GROUP BY ALL
    """, [pk, *mp])
    c1, c2 = st.columns(2)
    if f.has_phases:
        by_over = arrive.groupby("entry_over", as_index=False).innings.sum()
        with c1:
            ui.chart_with_table(charts.columns(by_over, x="entry_over", y="innings", ytitle="Innings",
                                               xtitle="Over they came in"),
                                by_over, key="pl_entry_over", title="When they come in")
    by_wkts = arrive.groupby("entry_wickets_down", as_index=False).innings.sum()
    with c2 if f.has_phases else c1:
        ui.chart_with_table(charts.columns(by_wkts, x="entry_wickets_down", y="innings", ytitle="Innings",
                                           xtitle="Wickets down when they came in"),
                            by_wkts, key="pl_entry_wkts", title="Wickets down on arrival")
    st.caption("The phase filter does not apply to this section. Dismissals include run-outs.")

    partners = data.query(f"""
        SELECT any_value(partner) AS partner, count(*) AS stands, sum(runs) AS runs,
               round(avg(runs), 1) AS runs_per_stand,
               round(6.0 * sum(runs) / nullif(sum(balls), 0), 2) AS run_rate, max(runs) AS best,
               sum(own_runs) AS own_runs
        FROM (
            SELECT CASE WHEN player1_key = ? THEN player2_key ELSE player1_key END AS partner_key,
                   CASE WHEN player1_key = ? THEN player2_name ELSE player1_name END AS partner,
                   CASE WHEN player1_key = ? THEN player1_runs ELSE player2_runs END AS own_runs,
                   runs, balls
            FROM marts.mart_partnership
            WHERE (player1_key = ? OR player2_key = ?) AND match_key IN ({ms})
        )
        GROUP BY partner_key ORDER BY runs DESC LIMIT 10
    """, [pk, pk, pk, pk, pk, *mp])
    if not partners.empty:
        ui.chart_with_table(charts.ranked_bars(partners, label="partner", value="runs",
                                               hover=["stands", "runs_per_stand", "run_rate", "best"]),
                            partners, key="pl_partners", title="Best batting partners (runs together)",
                            caption="A stand's runs include extras. own_runs = this player's share.")

# --- bowling --------------------------------------------------------------------------------
bowl = data.scalar_row(f"""
    SELECT count(*) AS inns, sum(wickets) AS wkts, sum(legal_balls) AS balls,
           sum(runs_conceded) AS runs, any_value(balls_per_over) AS bpo,
           count(*) FILTER (WHERE is_three_plus_wickets) AS three_w,
           arg_max(wickets::varchar || '/' || runs_conceded::varchar, wickets * 1000 - runs_conceded) AS best
    FROM marts.mart_bowling_innings
    WHERE player_key = ? AND match_key IN ({ms})
""", [pk, *mp])
if bowl.get("inns") and bowl.get("balls"):
    st.subheader("Bowling")
    ui.kpi_row([
        ("Innings", ui.fmt(bowl["inns"]), None),
        ("Wickets", ui.fmt(bowl["wkts"]), "Bowler-credited dismissals only"),
        ("Economy", ui.fmt(bowl["runs"] * 6 / bowl["balls"], 2),
         "Runs conceded per 6 legal balls; byes and leg-byes not charged"),
        ("Average", ui.fmt(bowl["runs"] / bowl["wkts"] if bowl["wkts"] else None, 1), None),
        ("Strike rate", ui.fmt(bowl["balls"] / bowl["wkts"] if bowl["wkts"] else None, 1),
         "Balls per wicket"),
        ("Best", bowl.get("best") or "–", None),
    ])
    context_kpis("bowling")
    phase_sql, phase_params = f.phase_sql()
    wphase = data.query(f"""
        SELECT phase, sum(legal_balls) AS balls, sum(wickets) AS wickets,
               round(sum(runs_conceded) * 6.0 / nullif(sum(legal_balls), 0), 2) AS economy,
               round(100.0 * sum(dot_balls) / nullif(sum(legal_balls), 0), 1) AS dot_pct
        FROM marts.mart_bowling_phase
        WHERE player_key = ? AND match_key IN ({ms}) AND {phase_sql}
        GROUP BY 1
    """, [pk, *mp, *phase_params])
    if f.has_phases:
        c1, c2 = st.columns(2)
        with c1:
            ui.chart_with_table(charts.phase_bars(wphase, y="economy", ytitle="Economy", value_fmt=".2f"),
                                wphase, key="pl_bowl_phase", title="Economy by phase")
        with c2:
            ui.chart_with_table(charts.phase_bars(wphase, y="wickets", ytitle="Wickets", value_fmt=",.0f"),
                                wphase, key="pl_bowl_wk_phase", title="Wickets by phase")

# --- recent innings -------------------------------------------------------------------------
st.subheader("Recent innings")
recent = data.query(f"""
    SELECT strftime(b.start_date, '%Y-%m-%d') AS date, b.competition_short_name AS comp, b.batting_team_name AS team,
           b.bowling_team_name AS opponent, b.runs, b.balls_faced AS balls,
           round(b.strike_rate, 1) AS strike_rate, CASE WHEN b.is_out THEN b.dismissal_kind ELSE 'not out' END AS dismissal,
           coalesce(bw.wickets || '/' || bw.runs_conceded, '') AS bowling
    FROM marts.mart_batting_innings b
    LEFT JOIN marts.mart_bowling_innings bw
      ON bw.match_key = b.match_key AND bw.player_key = b.player_key
    WHERE b.player_key = ? AND b.match_key IN ({ms})
    ORDER BY b.start_date DESC LIMIT 20
""", [pk, *mp])
st.dataframe(recent, width="stretch", hide_index=True)
ui.footer()
