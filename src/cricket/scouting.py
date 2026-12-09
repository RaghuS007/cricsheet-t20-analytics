"""Scouting helpers: regressed context indexes and "players like X".

regressed_index: actual / expected x 100, after adding `k` balls of exactly average play, so a
hot 150-ball streak does not outrank a proven 1,500-ball record.
similar: players nearest a reference player on standardised profile columns (Euclidean).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def regressed_index(actual, expected, balls, k: float = 100.0, higher_is_better: bool = True):
    """Index (100 = context average) shrunk toward 100 by k balls of average play.
    higher_is_better=False inverts it (e.g. economy: fewer runs conceded = higher index)."""
    actual, expected, balls = (np.asarray(x, dtype=float) for x in (actual, expected, balls))
    with np.errstate(divide="ignore", invalid="ignore"):
        prior = k * expected / balls                     # expected output of k average balls
        num, den = actual + prior, expected + prior
        return 100 * (num / den if higher_is_better else den / num)


def similar(profiles: pd.DataFrame, ref, candidates, n: int = 10) -> pd.Series:
    """Distance from `ref` to each candidate (excluding ref) on the profile columns, standardised
    over all profiles; the n nearest, nearest first. Missing values count as the column mean."""
    z = (profiles - profiles.mean()) / profiles.std(ddof=0).replace(0, 1)
    z = z.fillna(0.0)
    pool = z.loc[[c for c in candidates if c != ref and c in z.index]]
    d = np.sqrt(((pool - z.loc[ref]) ** 2).sum(axis=1))
    return d.sort_values().head(n)
