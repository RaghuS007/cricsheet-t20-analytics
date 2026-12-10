"""Fielding, from mart_fielding (player x match, listed XI).

Fielders: catches per match in the field and run-outs per match (ranked bars), full table.
Wicketkeepers: dismissals per match kept (ranked bars), with catches and stumpings (table).
Tested before building (men, odd vs even matches, 30+ each): catches per match repeat (split-half r
0.69 T20, 0.63 ODI, 0.90 Test), run-outs per match less (about 0.32). Catches follow where a player
fields as much as their hands, and Cricsheet records no drops, so nothing here is a catching success rate.
"""

from __future__ import annotations

import streamlit as st
from lib import charts, data, ui

f = data.current_filters()
ms, mp = f.match_set()

st.title("Fielding")
st.caption("Catches, run-outs and stumpings: who takes the most chances that come their way.")
ui.applied_filters_caption(uses={"team", "venue"})

c1, c2 = st.columns([2, 1])
role = c1.radio("Role", ["fielders", "wicketkeepers"], horizontal=True, key="fi_role", format_func=str.capitalize,
                label_visibility="collapsed")
min_m = c2.slider("Minimum matches" + (" kept" if role == "wicketkeepers" else " in the field"), 5, 200,
                  50 if role == "fielders" else 20, 5, key=f"fi_min_{role}")
team_sql = "AND franchise_name = ?" if f.franchise else ""
team_p = [f.franchise] if f.franchise else []

if role == "fielders":
    rows = data.query(f"""
        SELECT player_key, any_value(coalesce(player_name, player_key)) AS player, count(*) AS matches,
               count(*) FILTER (WHERE is_keeper) AS matches_kept, sum(field_catches) AS catches,
               sum(caught_and_bowled) AS caught_and_bowled, sum(run_outs) AS run_outs,
               sum(run_outs_direct) AS run_outs_alone
        FROM marts.mart_fielding
        WHERE match_key IN ({ms}) {team_sql}
        GROUP BY 1
        -- regular keepers (a quarter or more of their matches) are listed under wicketkeepers: their
        -- catches "in the field" are too likely to be keeping the inference missed
        HAVING count(*) FILTER (WHERE NOT is_keeper) >= ? AND count(*) FILTER (WHERE is_keeper) < 0.25 * count(*)
    """, [*mp, *team_p, min_m])
    if rows.empty:
        ui.empty_state(f"Nobody has {min_m}+ matches in the field in this selection.")
        ui.footer()
        st.stop()
    in_field = rows.matches - rows.matches_kept
    rows["catches_per_match"] = (rows.catches / in_field).round(2)
    rows["run_outs_per_match"] = (rows.run_outs / rows.matches).round(3)
    cols = ["player", "matches", "catches", "catches_per_match", "caught_and_bowled", "run_outs", "run_outs_alone",
            "run_outs_per_match"]
    c1, c2 = st.columns(2)
    for col, metric, fmt, title in ((c1, "catches_per_match", ".2f", "Catches per match in the field"),
                                    (c2, "run_outs_per_match", ".3f", "Run-outs per match")):
        d = rows.sort_values(metric, ascending=False).head(15)
        with col:
            ui.chart_with_table(charts.ranked_bars(d, label="player", value=metric, value_fmt=fmt,
                                                   hover=["matches", "catches", "run_outs"]),
                                d[cols], key=f"fi_{metric}", title=f"{title} ({min_m}+ matches)")
    st.caption("Catches exclude those taken while keeping wicket and caught-and-bowled (its own column); "
               "regular keepers (a quarter or more of their matches) are under Wicketkeepers. "
               "Run-outs credit every fielder named, so a throw and the keeper's take both count; 'alone' = the "
               "only fielder named (a direct hit, or the bowler or keeper breaking the stumps). Catches per match "
               "repeat strongly from one half of a player's matches to the other (0.69 T20, 0.90 Tests), mostly "
               "because of where they field: slips and the deep see more chances. Cricsheet records no drops, so "
               "this counts chances taken, not the share held.")
    st.subheader("All fielders")
    st.dataframe(rows.sort_values("catches", ascending=False)[cols], hide_index=True, width="stretch")
else:
    rows = data.query(f"""
        SELECT player_key, any_value(coalesce(player_name, player_key)) AS player,
               count(*) FILTER (WHERE is_keeper) AS matches_kept,
               sum(keeper_catches) AS catches, sum(stumpings) FILTER (WHERE is_keeper) AS stumpings,
               sum(run_outs) FILTER (WHERE is_keeper) AS run_outs,
               count(*) FILTER (WHERE is_keeper AND keeper_source = 'inferred') AS inferred
        FROM marts.mart_fielding
        WHERE match_key IN ({ms}) {team_sql}
        GROUP BY 1 HAVING count(*) FILTER (WHERE is_keeper) >= ?
    """, [*mp, *team_p, min_m])
    if rows.empty:
        ui.empty_state(f"Nobody has kept wicket in {min_m}+ matches in this selection.")
        ui.footer()
        st.stop()
    rows["dismissals"] = rows.catches + rows.stumpings
    rows["dismissals_per_match"] = (rows.dismissals / rows.matches_kept).round(2)
    rows["stumping_pct"] = (100 * rows.stumpings / rows.dismissals.where(rows.dismissals > 0)).round(1)
    cols = ["player", "matches_kept", "dismissals", "dismissals_per_match", "catches", "stumpings", "stumping_pct",
            "run_outs"]
    d = rows.sort_values("dismissals_per_match", ascending=False).head(15)
    ui.chart_with_table(charts.ranked_bars(d, label="player", value="dismissals_per_match", value_fmt=".2f",
                                           hover=["matches_kept", "catches", "stumpings"]),
                        d[cols], key="fi_keepers", title=f"Dismissals per match kept ({min_m}+ matches)")
    st.caption("Cricsheet does not say who kept wicket. The team IPL database does for IPL 2008–2022; elsewhere "
               "the keeper is inferred from stumpings and catches for the side that season (right for 94.6% of "
               "the IPL matches where the keeper is known). Dismissals follow the bowling: keepers to spinners "
               "stump more, keepers to pace catch more. No missed chances are recorded.")
    st.subheader("All wicketkeepers")
    st.dataframe(rows.sort_values("dismissals", ascending=False)[cols], hide_index=True, width="stretch")
ui.footer()
