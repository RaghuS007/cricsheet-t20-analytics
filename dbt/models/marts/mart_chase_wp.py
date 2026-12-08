"""Grain: one row per delivery of mart_chase_state: the chasing side's win probability before
and after the ball, from cricket.winprob (fitted here, per format and gender, on the completed
non-DLS chases in the data). Null where a format/gender has too few chases to fit."""

import pandas as pd

from cricket import winprob


def model(dbt, session):
    dbt.config(materialized="table")
    df = dbt.ref("mart_chase_state").project(
        "delivery_key, match_key, match_format, gender, chasing_won, is_dls, balls_available, "
        "runs_needed_before, balls_left_before, wickets_in_hand_before, "
        "runs_needed_after, balls_left_after, wickets_in_hand_after").df()
    parts = []
    for _, g in df.groupby(["match_format", "gender"]):
        train = g[g.chasing_won.notna() & ~g.is_dls.astype(bool) & (g.runs_needed_before > 0)
                  & (g.balls_left_before > 0) & (g.wickets_in_hand_before > 0)]
        out = g[["delivery_key", "match_key"]].copy()
        if train.match_key.nunique() >= winprob.MIN_TRAIN_MATCHES:
            beta = winprob.fit(train.runs_needed_before, train.balls_left_before,
                               train.wickets_in_hand_before, train.balls_available,
                               train.chasing_won.astype(float))
            for s in ("before", "after"):
                out[f"wp_{s}"] = winprob.predict(beta, g[f"runs_needed_{s}"], g[f"balls_left_{s}"],
                                                 g[f"wickets_in_hand_{s}"], g.balls_available)
        else:
            out["wp_before"] = out["wp_after"] = float("nan")
        parts.append(out)
    if not parts:
        return pd.DataFrame({"delivery_key": pd.Series(dtype=str), "match_key": pd.Series(dtype=str),
                             "wp_before": pd.Series(dtype=float), "wp_after": pd.Series(dtype=float)})
    return pd.concat(parts, ignore_index=True)
