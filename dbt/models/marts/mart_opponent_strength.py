"""Grain: role x gender x format x season (start year) x opponent. How much more (> 1) or less
(< 1) than the context average players produce against this opponent, from cricket.opponent
(own-side and opponent strength fitted together, shrunk toward 1).
  role = batting: the opponent is the bowling side, so opp_runs_factor > 1 = a weak attack.
  role = bowling: the opponent is the batting side, so opp_runs_factor > 1 = a strong batting side.
Each season is fitted on that season plus the one before and after (WINDOW). One season alone has
too few games between associate and full-member sides to place the associates' level, and
shrinkage then pulls them to par. K_RUNS / K_OUTS: runs / outs of average evidence each factor
is shrunk by. Both were chosen by checking known cases (e.g. men's T20Is 2022-24: India,
England and Netherlands' attacks < 0.8; Japan, Indonesia and Mongolia's ~1 or above)."""

import pandas as pd

from cricket import opponent

K_RUNS = 50.0
K_OUTS = 2.5
WINDOW = 1  # seasons either side
KEYS = ["role", "gender", "match_format"]


def model(dbt, session):
    dbt.config(materialized="table")
    pairs = dbt.ref("int_player_context").aggregate(
        "role, gender, match_format, season_start_year AS yr, own_team_key AS own, opp_team_key AS opp, "
        "sum(runs) AS runs, sum(exp_runs) AS exp_runs, sum(outs) AS outs, sum(exp_outs) AS exp_outs",
        "role, gender, match_format, season_start_year, own_team_key, opp_team_key",
    ).df()
    pairs = pairs.dropna(subset=["own", "opp", "yr", "exp_runs", "exp_outs"])
    out = []
    for key, g in pairs.groupby(KEYS):
        for yr in sorted(g.yr.unique()):
            w = g[g.yr.between(yr - WINDOW, yr + WINDOW)].groupby(["own", "opp"], as_index=False)[
                ["runs", "exp_runs", "outs", "exp_outs"]].sum()
            _, f_runs = opponent.fit(w.rename(columns={"runs": "actual", "exp_runs": "expected"}), k=K_RUNS)
            _, f_outs = opponent.fit(w.rename(columns={"outs": "actual", "exp_outs": "expected"}), k=K_OUTS)
            played = set(g.loc[g.yr == yr, "opp"])  # keep only opponents seen this season
            f = pd.DataFrame({"opp_runs_factor": f_runs, "opp_outs_factor": f_outs})
            f = f[f.index.isin(played)]
            f.index.name = "opp_team_key"
            out.append(f.reset_index().assign(**dict(zip(KEYS, key, strict=True)), season_start_year=int(yr)))
    cols = [*KEYS, "season_start_year", "opp_team_key", "opp_runs_factor", "opp_outs_factor"]
    if not out:
        return pd.DataFrame({c: pd.Series(dtype=float if c.endswith("factor") else
                                          ("int64" if c == "season_start_year" else str)) for c in cols})
    return pd.concat(out, ignore_index=True)[cols]
