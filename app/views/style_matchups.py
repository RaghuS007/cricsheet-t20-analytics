"""Style matchups: matchups by bowling type and batting hand rather than by individual player.

A batter has faced one bowler 40 balls but leg-spin 1,500, so type-level records are what
analysts plan with. Three views:
  * a batter against each bowling type (strike rate, balls per dismissal, by phase);
  * a bowler against left- and right-handed batters;
  * leaders: best batters against one bowling type, best bowlers against one batting hand.
Types come from dim_player (team IPL database, then Wikipedia / Wikidata). Balls whose player
has no known style are counted as "Unknown", and the page says how many there are.
Same filters as Matchups: gender, format, competition, seasons, phase. Team and venue are not
applied.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

MIN_BALLS = 30  # below this a type-level rate is not shown in charts

f = data.current_filters()
ph, pp = f.phase_sql("m.phase")
flt = f"""m.gender = ? AND m.match_format = ? AND m.team_type IN ({', '.join('?' * len(f.team_types))})
          AND m.season_start_year BETWEEN ? AND ?
          {"AND m.competition_key IN (" + ",".join("?" * len(f.competitions)) + ")" if f.competitions else ""}
          AND {ph}"""
fp = [f.gender, f.match_format, *f.team_types, *f.seasons, *f.competitions, *pp]

AGG = """sum(m.balls_faced) AS balls, sum(m.runs) AS runs, sum(m.dismissals) AS dismissals,
         round(100.0 * sum(m.runs) / nullif(sum(m.balls_faced), 0), 1) AS strike_rate,
         round(sum(m.runs) / nullif(sum(m.dismissals), 0), 1) AS average,
         round(sum(m.balls_faced) / nullif(sum(m.dismissals), 0), 1) AS balls_per_dismissal,
         round(100.0 * sum(m.dot_balls) / nullif(sum(m.balls_faced), 0), 1) AS dot_pct,
         round(100.0 * (sum(m.fours) + sum(m.sixes)) / nullif(sum(m.balls_faced), 0), 1) AS boundary_pct"""

# Bowler dim_player row `w` -> one of a few groups analysts plan with. Order = display order.
GROUPS = ["Right-arm pace", "Left-arm pace", "Off-spin", "Leg-spin", "Left-arm orthodox",
          "Left-arm wrist-spin", "Other / arm unknown", "Unknown"]
GROUP_SQL = """CASE
    WHEN w.bowling_style = 'Left-arm orthodox' THEN 'Left-arm orthodox'
    WHEN w.bowling_style = 'Left-arm wrist-spin' THEN 'Left-arm wrist-spin'
    WHEN w.bowling_style LIKE '%off-break' THEN 'Off-spin'
    WHEN w.bowling_style LIKE '%leg-break' THEN 'Leg-spin'
    WHEN w.bowling_type = 'pace' AND w.bowling_arm = 'left' THEN 'Left-arm pace'
    WHEN w.bowling_type = 'pace' AND w.bowling_arm = 'right' THEN 'Right-arm pace'
    WHEN w.bowling_type IS NOT NULL THEN 'Other / arm unknown'
    ELSE 'Unknown' END"""
HAND_SQL = "CASE b.batting_hand WHEN 'left' THEN 'Left-handers' WHEN 'right' THEN 'Right-handers' ELSE 'Unknown' END"
HANDS = ["Right-handers", "Left-handers"]
JOINS = """FROM marts.mart_matchups m
           LEFT JOIN core.dim_player w ON w.player_key = m.bowler_key
           LEFT JOIN core.dim_player b ON b.player_key = m.batter_key"""


def coverage_note(df, col: str, what: str) -> None:
    total = df.balls.sum()
    unknown = df.loc[df[col] == "Unknown", "balls"].sum()
    if total and unknown:
        msg = (f"{100 * unknown / total:.0f}% of these balls are against {what} with no known style or hand, "
               "shown as Unknown.")
        if not data.is_enriched():
            msg += " Run `cricket enrich`, then transform and publish, to fill in more players."
        st.caption(msg)


def by_phase_chart(df, *, x: str, order: list[str], key: str, title: str) -> None:
    """Strike rate by x, one bar per phase in the fixed phase colours."""
    if not f.has_phases:
        return
    d = df[(df.balls >= MIN_BALLS) & df[x].isin(order)].assign(
        phase=lambda t: t.phase.map(charts.PHASE_LABEL))
    if d.empty:
        return
    d[x] = d[x].astype("category").cat.set_categories(order)
    d = d.sort_values(x)
    ui.chart_with_table(charts.grouped_bars(d, x=x, y="strike_rate", series="phase", ytitle="Strike rate",
                                            color_map=charts.phase_colors(),
                                            order=[charts.PHASE_LABEL[p] for p in charts.PHASE_ORDER]),
                        d, key=key, title=title, caption=f"Bars with fewer than {MIN_BALLS} balls are left out.")


st.title("Style Matchups")
st.caption("Records against bowling types and batting hands: much bigger samples than one batter against "
           "one bowler.")
mode = st.radio("View", ["Batter vs bowling types", "Bowler vs left / right-handers", "Leaders"],
                horizontal=True, key="sm_mode", label_visibility="collapsed")

if mode == "Batter vs bowling types":
    batters = data.query(f"""
        SELECT m.batter_key, any_value(m.batter_name) AS name, sum(m.balls_faced) AS balls
        FROM marts.mart_matchups m WHERE {flt} GROUP BY 1 HAVING sum(m.balls_faced) >= 60 ORDER BY balls DESC
    """, fp)
    if batters.empty:
        ui.empty_state()
        st.stop()
    blabel = dict(zip(batters.batter_key, batters.name, strict=True))
    bk = st.selectbox("Batter", list(blabel), format_func=blabel.get, key="sm_batter")
    ui.applied_filters_caption(uses={"phase"})

    t = data.query(f"""
        SELECT {GROUP_SQL} AS bowling_type, {AGG} {JOINS}
        WHERE m.batter_key = ? AND {flt} GROUP BY 1
    """, [bk, *fp])
    t = t.assign(_o=t.bowling_type.map(GROUPS.index)).sort_values("_o").drop(columns="_o")
    known = t[(t.bowling_type != "Unknown") & (t.balls >= MIN_BALLS)]
    if known.empty:
        ui.empty_state(f"No bowling type has {MIN_BALLS}+ balls against this batter with a known style.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            ui.chart_with_table(charts.ranked_bars(known, label="bowling_type", value="strike_rate",
                                                   value_fmt=".1f", hover=["balls", "dismissals"]),
                                t, key="sm_bat_sr", title="Strike rate by bowling type")
        with c2:
            outs = known[known.dismissals > 0]
            ui.chart_with_table(charts.ranked_bars(outs, label="bowling_type", value="balls_per_dismissal",
                                                   value_fmt=".1f", hover=["balls", "dismissals"]),
                                outs, key="sm_bat_bpd", title="Balls per dismissal (lower = more vulnerable)")
        st.caption(f"Types with fewer than {MIN_BALLS} balls are left out of the charts; "
                   "the tables show everything. Dismissals are bowler-credited (run-outs excluded).")
    coverage_note(t, "bowling_type", "bowlers")

    tp = data.query(f"""
        SELECT {GROUP_SQL} AS bowling_type, m.phase, {AGG} {JOINS}
        WHERE m.batter_key = ? AND {flt} GROUP BY 1, 2
    """, [bk, *fp])
    by_phase_chart(tp, x="bowling_type", order=GROUPS[:-1], key="sm_bat_phase",
                   title="Strike rate by bowling type and phase")

elif mode == "Bowler vs left / right-handers":
    bowlers = data.query(f"""
        SELECT m.bowler_key, any_value(m.bowler_name) AS name, sum(m.balls_faced) AS balls
        FROM marts.mart_matchups m WHERE {flt} GROUP BY 1 HAVING sum(m.balls_faced) >= 60 ORDER BY balls DESC
    """, fp)
    if bowlers.empty:
        ui.empty_state()
        st.stop()
    wlabel = dict(zip(bowlers.bowler_key, bowlers.name, strict=True))
    wk = st.selectbox("Bowler", list(wlabel), format_func=wlabel.get, key="sm_bowler")
    ui.applied_filters_caption(uses={"phase"})

    t = data.query(f"""
        SELECT {HAND_SQL} AS batting_hand, {AGG} {JOINS}
        WHERE m.bowler_key = ? AND {flt} GROUP BY 1 ORDER BY balls DESC
    """, [wk, *fp])
    known = t[t.batting_hand.isin(HANDS) & (t.balls >= MIN_BALLS)]
    if known.empty:
        ui.empty_state(f"No batting hand has {MIN_BALLS}+ balls from this bowler with a known hand.")
    else:
        c1, c2 = st.columns(2)
        with c1:
            ui.chart_with_table(charts.ranked_bars(known, label="batting_hand", value="strike_rate",
                                                   value_fmt=".1f", hover=["balls", "dismissals"]),
                                t, key="sm_bowl_sr", title="Batters' strike rate against this bowler (lower = better)")
        with c2:
            outs = known[known.dismissals > 0]
            ui.chart_with_table(charts.ranked_bars(outs, label="batting_hand", value="balls_per_dismissal",
                                                   value_fmt=".1f", hover=["balls", "dismissals"]),
                                outs, key="sm_bowl_bpd", title="Balls per wicket (lower = better)")
        st.caption("Runs are off the bat; wides and no-balls are not included. "
                   "Wickets are bowler-credited.")
    coverage_note(t, "batting_hand", "batters")

    tp = data.query(f"""
        SELECT {HAND_SQL} AS batting_hand, m.phase, {AGG} {JOINS}
        WHERE m.bowler_key = ? AND {flt} GROUP BY 1, 2
    """, [wk, *fp])
    by_phase_chart(tp, x="batting_hand", order=HANDS, key="sm_bowl_phase",
                   title="Batters' strike rate against this bowler, by hand and phase")

else:
    ui.applied_filters_caption(uses={"phase"})
    c1, c2 = st.columns([2, 1])
    who = c1.radio("Leaders", ["Batters vs a bowling type", "Bowlers vs a batting hand"], horizontal=True,
                   key="sm_lead_kind")
    min_b = c2.slider("Minimum balls", 30, 600, 120, 30, key="sm_lead_min")
    if who == "Batters vs a bowling type":
        g = st.selectbox("Bowling type", GROUPS[:-2], key="sm_lead_type")
        t = data.query(f"""
            SELECT any_value(m.batter_name) AS batter, {AGG} {JOINS}
            WHERE ({GROUP_SQL}) = ? AND {flt}
            GROUP BY m.batter_key HAVING sum(m.balls_faced) >= ?
        """, [g, *fp, min_b])
        if t.empty:
            ui.empty_state(f"No batter has faced {min_b}+ balls of {g} in this selection.")
        else:
            c1, c2 = st.columns(2)
            fast = t.sort_values("strike_rate", ascending=False).head(10)
            safe = t[t.dismissals > 0].sort_values("average", ascending=False).head(10)
            with c1:
                ui.chart_with_table(charts.ranked_bars(fast, label="batter", value="strike_rate", value_fmt=".1f",
                                                       hover=["balls", "dismissals"]),
                                    fast, key="sm_lead_fast", title=f"Fastest scorers against {g}")
            with c2:
                ui.chart_with_table(charts.ranked_bars(safe, label="batter", value="average", value_fmt=".1f",
                                                       hover=["balls", "strike_rate"]),
                                    safe, key="sm_lead_avg", title=f"Highest average against {g}")
    else:
        hand = st.selectbox("Batting hand", HANDS, key="sm_lead_hand")
        t = data.query(f"""
            SELECT any_value(m.bowler_name) AS bowler, {AGG} {JOINS}
            WHERE ({HAND_SQL}) = ? AND {flt}
            GROUP BY m.bowler_key HAVING sum(m.balls_faced) >= ?
        """, [hand, *fp, min_b])
        if t.empty:
            ui.empty_state(f"No bowler has bowled {min_b}+ balls to {hand.lower()} in this selection.")
        else:
            c1, c2 = st.columns(2)
            wkts = t.sort_values(["dismissals", "strike_rate"], ascending=[False, True]).head(10)
            dots = t.sort_values("dot_pct", ascending=False).head(10)
            with c1:
                ui.chart_with_table(charts.ranked_bars(wkts, label="bowler", value="dismissals",
                                                       hover=["balls", "strike_rate"]),
                                    wkts, key="sm_lead_wkts", title=f"Most wickets against {hand.lower()}")
            with c2:
                ui.chart_with_table(charts.ranked_bars(dots, label="bowler", value="dot_pct", value_fmt=".1f",
                                                       hover=["balls", "strike_rate"]),
                                    dots, key="sm_lead_dots", title=f"Highest dot % against {hand.lower()}")
    st.caption("Only players whose style or hand is known are ranked, so some names may be missing."
               + ("" if data.is_enriched() else " Running `cricket enrich` fills in many more players."))
ui.footer()
