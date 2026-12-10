"""Test cricket depth (multi-day format only), from the innings marts and mart_test_chase.

1. Innings by innings: batting average and strike rate in the match's 1st-4th innings (columns),
   and one player's average per innings next to what the league pattern expects of them (table).
2. Fourth-innings chases: won / drawn / lost by target (grouped columns) and the highest
   successful chases (table).
3. Venues: the drop in batting average from the 1st to the 4th innings (ranked bars), with chases
   won and the highest chase (table).
4. Bowlers: the league's 1st vs 2nd bowling innings, and each bowler's (table, no ranking).
Tested before building (men's Tests, odd vs even matches): a venue's 1st-to-4th-innings drop repeats
(split-half r 0.45, 32 venues); a batter's late-innings average against their own (r -0.07) and a
bowler's 2nd-innings strike rate against their 1st (r 0.17) do not, so players are not ranked on them.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Test cricket")
st.caption("How a Test changes from the first innings to the fourth: batting, chases, venues and bowlers.")
if f.match_format != "test":
    ui.empty_state("This page covers multi-day cricket. Pick Test in the sidebar.")
    st.stop()
ui.applied_filters_caption(uses={"venue"})

# --- innings by innings --------------------------------------------------------------------
st.subheader("Innings by innings")
by_inn = data.query(f"""
    SELECT innings_no AS innings, count(*) AS innings_batted, sum(runs) AS runs,
           count(*) FILTER (WHERE is_out) AS outs, sum(balls_faced) AS balls
    FROM marts.mart_batting_innings
    WHERE match_key IN ({ms}) AND innings_no BETWEEN 1 AND 4
    GROUP BY 1 ORDER BY 1
""", mp)
if by_inn.empty:
    ui.empty_state()
    st.stop()
by_inn["average"] = (by_inn.runs / by_inn.outs).round(2)
by_inn["strike_rate"] = (100 * by_inn.runs / by_inn.balls).round(1)
by_inn["label"] = by_inn.innings.map({1: "1st", 2: "2nd", 3: "3rd", 4: "4th"})
c1, c2 = st.columns(2)
for col, metric, title in ((c1, "average", "Batting average"), (c2, "strike_rate", "Strike rate")):
    with col:
        fig = charts.columns(by_inn, x="label", y=metric, ytitle=title, value_fmt=".1f",
                             xtitle="Innings of the match")
        ui.chart_with_table(fig, by_inn.drop(columns="label"), key=f"tc_{metric}", title=f"{title} by innings")
st.caption("Pitches wear, so runs cost more wickets as a Test goes on. Innings of the match, so after a "
           "follow-on the same side bats 2nd and 3rd.")

players = data.query(f"""
    SELECT player_key, any_value(player_name) AS player, count(*) AS n
    FROM marts.mart_batting_innings WHERE match_key IN ({ms}) AND innings_no BETWEEN 1 AND 4
    GROUP BY 1 HAVING count(*) >= 20 ORDER BY n DESC
""", mp)
names = dict(zip(players.player_key, players.player.fillna(players.player_key), strict=True))
pk = st.selectbox("One batter (20+ innings in the selection)", list(names), index=None, format_func=lambda k: names.get(k, k),
                  key="tc_player", placeholder="Type a name")
if pk:
    p = data.query(f"""
        SELECT innings_no AS innings, count(*) AS innings_batted, sum(runs) AS runs,
               count(*) FILTER (WHERE is_out) AS outs
        FROM marts.mart_batting_innings
        WHERE player_key = ? AND match_key IN ({ms}) AND innings_no BETWEEN 1 AND 4
        GROUP BY 1 ORDER BY 1
    """, [pk, *mp])
    p["average"] = (p.runs / p.outs.where(p.outs > 0)).round(2)
    overall = p.runs.sum() / max(p.outs.sum(), 1)
    league = by_inn.runs.sum() / by_inn.outs.sum()
    p = p.merge(by_inn[["innings", "average"]].rename(columns={"average": "league"}), on="innings")
    p["expected"] = (overall * p.league / league).round(2)
    st.dataframe(p.drop(columns="league"), hide_index=True, width="stretch")
    st.caption("Expected: the batter's overall average scaled by how the league's average changes with the "
               "innings. Gaps from it are mostly luck: a batter's late-innings average against their own does "
               "not repeat from one half of their matches to the other (men's Tests and first-class cricket).")

# --- fourth-innings chases -----------------------------------------------------------------
st.subheader("Fourth-innings chases")
chases = data.query(f"""
    SELECT strftime(start_date, '%Y-%m-%d') AS date, chasing_team_name AS chasing, defending_team_name AS defending,
           venue_name AS venue, venue_key, competition_short_name AS competition, target::INT AS target,
           chase_runs::INT AS runs, chase_wickets::INT AS wickets, chase_won, chase_drawn, chase_lost
    FROM marts.mart_test_chase WHERE match_key IN ({ms})
""", mp)
if chases.empty:
    ui.empty_state("No fourth innings in this selection.")
else:
    chases["target_band"] = (chases.target // 50 * 50).clip(upper=450)
    bands = chases.groupby("target_band").agg(chases=("target", "size"), won=("chase_won", "mean"),
                                              drawn=("chase_drawn", "mean"), lost=("chase_lost", "mean"))
    bands = (100 * bands[["won", "drawn", "lost"]]).round(1).assign(chases=bands.chases).reset_index()
    bands["target"] = bands.target_band.map(lambda b: "450+" if b == 450 else f"{b}–{b + 49}")
    long = bands.melt(id_vars=["target"], value_vars=["won", "drawn", "lost"], var_name="result",
                      value_name="pct")
    long["result"] = long.result.str.capitalize()
    s = charts.tokens()["series"]
    fig = charts.grouped_bars(long, x="target", y="pct", series="result", ytitle="% of chases",
                              color_map={"Won": s[0], "Drawn": charts.tokens()["context"], "Lost": s[1]},
                              order=["Won", "Drawn", "Lost"])
    fig.update_xaxes(type="category", title_text="Target")
    ui.chart_with_table(fig, bands[["target", "chases", "won", "drawn", "lost"]], key="tc_bands",
                        title="Result of the chase, by target")
    st.markdown("**Highest successful chases**")
    st.dataframe(chases[chases.chase_won].sort_values("target", ascending=False).head(10)
                 [["date", "chasing", "defending", "venue", "competition", "target", "runs", "wickets"]],
                 hide_index=True, width="stretch")
    st.caption("Target derived from the scores (Cricsheet records none for multi-day cricket): the defending "
               "side's runs minus the chasing side's first-innings runs, plus one. Drawn includes ties.")

# --- venues --------------------------------------------------------------------------------
st.subheader("Venues: batting last")
min_m = st.slider("Minimum matches at the venue", 3, 30, 8, 1, key="tc_min")
venues = data.query(f"""
    SELECT venue_key, any_value(venue_name) AS venue, any_value(venue_city) AS city,
           count(DISTINCT match_key) AS matches,
           sum(runs) FILTER (WHERE innings_no = 1) / nullif(count(*) FILTER (WHERE innings_no = 1 AND is_out), 0)
             AS first_inns_avg,
           sum(runs) FILTER (WHERE innings_no = 4) / nullif(count(*) FILTER (WHERE innings_no = 4 AND is_out), 0)
             AS fourth_inns_avg
    FROM marts.mart_batting_innings
    WHERE match_key IN ({ms}) AND innings_no BETWEEN 1 AND 4
    GROUP BY 1 HAVING count(DISTINCT match_key) >= ?
""", [*mp, min_m])
venues = venues.dropna(subset=["first_inns_avg", "fourth_inns_avg"])
# several grounds share a name (e.g. "The County Ground"): add the city so chart labels stay distinct
dup = venues.venue.duplicated(keep=False)
venues.loc[dup, "venue"] = venues.venue[dup] + ", " + venues.city[dup].fillna(venues.venue_key[dup])
if venues.empty:
    ui.empty_state(f"No venue has {min_m}+ matches with a fourth innings in this selection.")
else:
    if not chases.empty:
        cv = chases.groupby("venue_key").agg(chases=("target", "size"), chases_won=("chase_won", "sum"))
        best = chases[chases.chase_won].groupby("venue_key").target.max().rename("highest_chase")
        venues = venues.merge(cv, on="venue_key", how="left").merge(best, on="venue_key", how="left")
    venues["drop"] = (venues.first_inns_avg - venues.fourth_inns_avg).round(1)
    venues[["first_inns_avg", "fourth_inns_avg"]] = venues[["first_inns_avg", "fourth_inns_avg"]].round(1)
    cols = ["venue", "matches", "drop", "first_inns_avg", "fourth_inns_avg"] + \
        [c for c in ("chases", "chases_won", "highest_chase") if c in venues]
    d = venues.sort_values("drop", ascending=False).head(15)
    ui.chart_with_table(charts.ranked_bars(d, label="venue", value="drop", value_fmt=".1f",
                                           hover=["first_inns_avg", "fourth_inns_avg", "matches"]),
                        d[cols], key="tc_venue",
                        title=f"Hardest to bat last: drop in batting average, 1st to 4th innings ({min_m}+ matches)")
    st.caption("Runs per wicket in the match's first innings minus in its fourth. This repeats at a venue: "
               "between one half of its men's Tests and the other the correlation is 0.45. Few venues host "
               "enough Tests for a precise figure, so read small gaps as ties.")
    st.dataframe(venues.sort_values("drop", ascending=False)[cols], hide_index=True, width="stretch")

# --- bowlers -------------------------------------------------------------------------------
st.subheader("Bowlers: second innings against first")
bw = data.query(f"""
    WITH b AS (
        SELECT *, dense_rank() OVER (PARTITION BY match_key, bowling_team_key ORDER BY innings_no) AS bowl_inns
        FROM marts.mart_bowling_innings WHERE match_key IN ({ms}) AND innings_no BETWEEN 1 AND 4
    )
    SELECT player_key, any_value(player_name) AS player, bowl_inns, sum(runs_conceded) AS runs,
           sum(wickets) AS wickets, sum(legal_balls) AS balls
    FROM b GROUP BY 1, 3
""", mp)
if bw.empty:
    ui.empty_state()
    ui.footer()
    st.stop()
lg = bw.groupby("bowl_inns")[["runs", "wickets", "balls"]].sum().reset_index()
lg["innings"] = lg.bowl_inns.map({1: "First", 2: "Second"})
lg["average"] = (lg.runs / lg.wickets).round(2)
lg["strike_rate"] = (lg.balls / lg.wickets).round(1)
lg["economy"] = (6 * lg.runs / lg.balls).round(2)
st.dataframe(lg[["innings", "wickets", "average", "strike_rate", "economy"]], hide_index=True, width="stretch")
min_w = st.slider("Minimum wickets in each", 5, 100, 20, 5, key="tc_minw")
w = bw.pivot_table(index=["player_key", "player"], columns="bowl_inns", values=["runs", "wickets", "balls"],
                   aggfunc="sum")
w.columns = [f"{a}_{b}" for a, b in w.columns]
w = w.reset_index()
need = {"wickets_1", "wickets_2"}
w = w[w.wickets_1.ge(min_w) & w.wickets_2.ge(min_w)] if need <= set(w.columns) else w.iloc[0:0]
if w.empty:
    ui.empty_state(f"No bowler has {min_w}+ wickets in both bowling innings in this selection.")
else:
    out = pd.DataFrame({
        "player": w.player.fillna(w.player_key),
        "wickets_1st": w.wickets_1.astype(int), "average_1st": (w.runs_1 / w.wickets_1).round(2),
        "strike_rate_1st": (w.balls_1 / w.wickets_1).round(1),
        "wickets_2nd": w.wickets_2.astype(int), "average_2nd": (w.runs_2 / w.wickets_2).round(2),
        "strike_rate_2nd": (w.balls_2 / w.wickets_2).round(1),
    })
    st.dataframe(out.sort_values("wickets_2nd", ascending=False), hide_index=True, width="stretch")
st.caption("A side's first and second bowling innings of the match (after a follow-on the second comes "
           "straight after the first). Across the league, wickets come cheaper second time round; who gains more than others barely repeats between one half of a bowler's matches and the "
           "other (correlation 0.17 for strike rate in men's Tests), so the table is a record, not a ranking.")
ui.footer()
