"""Team strength for opposition-adjusted stats.

Model: actual = expected x own[team] x opp[opponent], where expected is the context average
(competition x season x phase). Both sets of factors are fitted together by alternating
updates, each shrunk toward 1 by k units of average evidence. Fitting them together matters:
weak sides that mostly play each other concede little, and a one-step "runs conceded vs par"
rating would call their attacks strong. Here their low concessions are explained by the weak
batting they faced (a low own-factor on the other side), so their attacks are rated correctly.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def fit(df: pd.DataFrame, k: float, iters: int = 500, tol: float = 1e-9) -> tuple[pd.Series, pd.Series]:
    """df: one row per (own, opp) pair with columns own, opp, actual, expected.
    Returns (own factors, opp factors), each a Series indexed by team."""
    own_codes, own_idx = pd.factorize(df["own"])
    opp_codes, opp_idx = pd.factorize(df["opp"])
    act = df["actual"].to_numpy(float)
    exp = df["expected"].to_numpy(float)
    own_act = np.bincount(own_codes, act, len(own_idx))
    opp_act = np.bincount(opp_codes, act, len(opp_idx))
    a = np.ones(len(own_idx))
    o = np.ones(len(opp_idx))
    for _ in range(iters):
        a_new = (own_act + k) / (np.bincount(own_codes, exp * o[opp_codes], len(own_idx)) + k)
        o_new = (opp_act + k) / (np.bincount(opp_codes, exp * a_new[own_codes], len(opp_idx)) + k)
        done = max(np.abs(a_new - a).max(initial=0), np.abs(o_new - o).max(initial=0)) < tol
        a, o = a_new, o_new
        if done:
            break
    return pd.Series(a, index=own_idx), pd.Series(o, index=opp_idx)
