"""Umpires and reviews, from mart_review and mart_umpire_match.

1. Reviews: how often sides review and how often it works, batting side vs fielding side (KPIs),
   and the success rate by season (lines + table).
2. Umpires: LBWs in their matches against the context average (ranked bars, both directions,
   minimum-matches slider), with reviews of their decisions and how many were overturned (table).
3. Teams: reviews per match and success rates (table, not ranked).
Tested before building (men, odd vs even matches): an umpire's LBW index repeats (split-half r 0.64
Tests, 0.36 ODIs, 0.38 T20s), so it is ranked; the share of an umpire's reviewed decisions that are
overturned does not (-0.13 Tests, -0.12 T20s), nor does a team's review success (0.06 Tests, 0.00
ODIs), so those are shown, not ranked.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Umpires & reviews")
st.caption("Which umpires give more LBWs, and how sides use their reviews.")
ui.applied_filters_caption(uses={"venue"})

# --- reviews -------------------------------------------------------------------------------
st.subheader("Reviews")
rv = data.query(f"""
    SELECT season_start_year AS season, is_batting_review, count(DISTINCT match_key) AS matches,
           count(*) AS reviews, count(*) FILTER (WHERE is_overturned) AS overturned
    FROM marts.mart_review
    WHERE match_key IN ({ms}) AND decision <> 'technical failure'
    GROUP BY ALL
""", mp)
if rv.empty:
    st.info("No reviews are recorded for this selection. Cricsheet records them for most men's Tests since "
            "2015 and for some limited-overs matches.")
else:
    n_matches = data.scalar_row(f"""
        SELECT count(DISTINCT match_key) AS n FROM marts.mart_review
        WHERE match_key IN ({ms}) AND decision <> 'technical failure'
    """, mp)["n"]
    bat, fld = rv[rv.is_batting_review], rv[~rv.is_batting_review]
    ui.kpi_row([
        ("Reviews", ui.fmt(rv.reviews.sum()), f"In {ui.fmt(n_matches)} matches with reviews recorded."),
        ("Per match", ui.fmt(rv.reviews.sum() / n_matches, 1), "Both sides, matches with any review recorded."),
        ("Batting side: overturned", ui.fmt(100 * bat.overturned.sum() / max(bat.reviews.sum(), 1), 1, "%"),
         "Share of reviews by the batter that overturned an out decision."),
        ("Fielding side: overturned", ui.fmt(100 * fld.overturned.sum() / max(fld.reviews.sum(), 1), 1, "%"),
         "Share of reviews by the fielding side that overturned a not-out decision."),
    ])
    by = rv.groupby(["season", "is_batting_review"])[["reviews", "overturned"]].sum().reset_index()
    by["side"] = by.is_batting_review.map({True: "Batting side", False: "Fielding side"})
    by["overturned_pct"] = (100 * by.overturned / by.reviews).round(1)
    by = by[by.reviews >= 20]
    if by.season.nunique() > 1:
        fig = charts.lines(by, x="season", y="overturned_pct", series="side", ytitle="% overturned",
                           order=["Batting side", "Fielding side"], value_fmt=".1f")
        ui.chart_with_table(fig, by[["season", "side", "reviews", "overturned", "overturned_pct"]],
                            key="um_season", title="Reviews that overturned the decision, by season")
    st.caption("Overturned = the review succeeded. Seasons with fewer than 20 reviews by a side are left out. "
               "Cricsheet records reviews for most men's Tests since 2015 but only some limited-overs matches, "
               "so counts there are a sample.")

# --- umpires -------------------------------------------------------------------------------
st.subheader("Umpires: LBWs")
min_m = st.slider("Minimum matches", 5, 100, 20 if f.match_format == "test" else 30, 5, key="um_min")
ump = data.query(f"""
    SELECT umpire_key, any_value(umpire_name) AS umpire, count(*) AS matches, sum(lbw) AS lbw,
           sum(exp_lbw) AS exp_lbw, sum(reviews) AS reviews, sum(overturned) AS overturned,
           count(*) FILTER (WHERE has_reviews) AS matches_with_reviews
    FROM marts.mart_umpire_match
    WHERE match_key IN ({ms})
    GROUP BY 1 HAVING count(*) >= ? AND sum(exp_lbw) > 0
""", [*mp, min_m])
if ump.empty:
    ui.empty_state(f"No umpire has stood in {min_m}+ matches in this selection.")
else:
    ump["lbw_index"] = (100 * ump.lbw / ump.exp_lbw).round(0)
    ump["exp_lbw"] = ump.exp_lbw.round(1)
    ump["overturned_pct"] = (100 * ump.overturned / ump.reviews.where(ump.reviews > 0)).round(1)
    cols = ["umpire", "matches", "lbw_index", "lbw", "exp_lbw", "matches_with_reviews", "reviews", "overturned",
            "overturned_pct"]
    c1, c2 = st.columns(2)
    for col, sign, title in ((c1, 1, "More LBWs than average"), (c2, -1, "Fewer LBWs than average")):
        # plot the gap as positive points either way, so the most extreme umpire is on top
        d = ump.assign(points=sign * (ump.lbw_index - 100)).sort_values("points", ascending=False).head(12)
        d = d[d.points > 0]
        with col:
            if d.empty:
                ui.empty_state("Nobody in this direction.")
                continue
            ui.chart_with_table(charts.ranked_bars(d, label="umpire", value="points", value_fmt=".0f",
                                                   hover=["lbw", "exp_lbw", "matches"]),
                                d[cols], key=f"um_lbw_{sign}", title=f"{title} (%, {min_m}+ matches)")
    st.caption("LBW index: LBWs in the umpire's matches against what the average match in the same competition "
               "and season produces from the same number of balls (100 = average). Cricsheet does not say which "
               "end a decision came from, so both umpires in a match share its LBWs; the index still repeats "
               "between one half of an umpire's matches and the other (correlation 0.64 in Tests, about 0.37 in "
               "white-ball cricket). Not adjusted for venue: an umpire who stands mostly in one country (home "
               "umpires in domestic cricket, and in Tests during 2020–22) carries its conditions. Overturned: reviews of this umpire's decisions that succeeded. It is not "
               "ranked: the overturned share does not repeat from one half of an umpire's matches to the other.")
    st.dataframe(ump.sort_values("lbw_index", ascending=False)[cols], hide_index=True, width="stretch")

# --- teams ---------------------------------------------------------------------------------
st.subheader("Teams' reviews")
tm = data.query(f"""
    SELECT review_by_name AS team, count(DISTINCT match_key) AS matches, count(*) AS reviews,
           count(*) FILTER (WHERE is_batting_review) AS batting_reviews,
           count(*) FILTER (WHERE is_batting_review AND is_overturned) AS batting_overturned,
           count(*) FILTER (WHERE NOT is_batting_review) AS fielding_reviews,
           count(*) FILTER (WHERE NOT is_batting_review AND is_overturned) AS fielding_overturned
    FROM marts.mart_review
    WHERE match_key IN ({ms}) AND decision <> 'technical failure'
    GROUP BY 1 HAVING count(*) >= 20
""", mp)
if tm.empty:
    ui.empty_state("No side has 20+ reviews recorded in this selection.")
else:
    tm["batting_overturned_pct"] = (100 * tm.batting_overturned / tm.batting_reviews.where(tm.batting_reviews > 0)
                                    ).round(1)
    tm["fielding_overturned_pct"] = (100 * tm.fielding_overturned / tm.fielding_reviews.where(
        tm.fielding_reviews > 0)).round(1)
    tm["overturned_pct"] = (100 * (tm.batting_overturned + tm.fielding_overturned) / tm.reviews).round(1)
    st.dataframe(tm.sort_values("reviews", ascending=False)
                 [["team", "matches", "reviews", "overturned_pct", "batting_reviews", "batting_overturned_pct",
                   "fielding_reviews", "fielding_overturned_pct"]], hide_index=True, width="stretch")
    st.caption("Sides with 20+ reviews recorded. Matches = matches in which the side reviewed. A record, not a "
               "ranking: a side's success rate does not repeat from one half of its matches to the other "
               "(correlation 0.06 in Tests, 0.00 in ODIs).")
ui.footer()
