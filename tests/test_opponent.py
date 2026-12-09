"""cricket.opponent: recovers known strengths, including weak sides that mostly play each other."""

import itertools

import numpy as np
import pandas as pd

from cricket import opponent


def _league(bat: dict, bowl: dict, games: dict, exp_per_game=150.0):
    """Runs scored = expected x batting strength of `own` x weakness of the `opp` attack."""
    rows = [{"own": a, "opp": b, "expected": exp_per_game * n, "actual": exp_per_game * n * bat[a] * bowl[b]}
            for (a, b), n in games.items()]
    return pd.DataFrame(rows)


def test_recovers_strengths_up_to_scale():
    bat = {"A": 1.2, "B": 1.0, "C": 0.8}
    bowl = {"A": 0.8, "B": 1.0, "C": 1.3}   # C's attack concedes most
    games = {(x, y): 10 for x, y in itertools.permutations(bat, 2)}
    own, opp = opponent.fit(_league(bat, bowl, games), k=0.0)
    # ratios are identified (overall scale is not): compare relative to B
    assert np.isclose(own["A"] / own["B"], 1.2, rtol=1e-3) and np.isclose(own["C"] / own["B"], 0.8, rtol=1e-3)
    assert np.isclose(opp["C"] / opp["B"], 1.3, rtol=1e-3) and np.isclose(opp["A"] / opp["B"], 0.8, rtol=1e-3)


def test_weak_sides_playing_each_other_are_not_rated_strong_attacks():
    # Strong sides S1, S2 and weak sides W1, W2: weak attacks (bowl 1.3) concede little in raw terms
    # because they mostly bowl to weak batting (bat 0.6). A one-step rating would call them strong.
    bat = {"S1": 1.1, "S2": 1.1, "W1": 0.6, "W2": 0.6}
    bowl = {"S1": 0.9, "S2": 0.9, "W1": 1.3, "W2": 1.3}
    games = {("S1", "S2"): 20, ("S2", "S1"): 20, ("W1", "W2"): 20, ("W2", "W1"): 20,
             ("S1", "W1"): 2, ("W1", "S1"): 2, ("S2", "W2"): 2, ("W2", "S2"): 2}
    df = _league(bat, bowl, games)
    one_step = df.groupby("opp").apply(lambda g: g.actual.sum() / g.expected.sum(), include_groups=False)
    assert one_step["W1"] < one_step["S1"]           # the naive rating gets it backwards
    _, opp = opponent.fit(df, k=0.0)
    assert opp["W1"] / opp["S1"] > 1.3               # the joint fit puts the weak attacks where they belong


def test_shrinkage_keeps_small_samples_near_par():
    df = pd.DataFrame([{"own": "X", "opp": "Y", "expected": 10.0, "actual": 20.0}])
    _, opp = opponent.fit(df, k=300.0)
    assert 1.0 < opp["Y"] < 1.05
