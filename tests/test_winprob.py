"""cricket.winprob: finished states, recovery of a known model, and cricket-sense monotonicity."""

import numpy as np

from cricket import winprob


def _synthetic(n=60_000, seed=0):
    rng = np.random.default_rng(seed)
    total = np.full(n, 120.0)
    b = rng.integers(1, 121, n).astype(float)
    w = rng.integers(1, 11, n).astype(float)
    r = np.maximum(1.0, np.round(b * rng.uniform(0.3, 2.5, n)))
    true_logit = 1.5 - 3.0 * np.minimum(r / b, 6) + 0.35 * w
    won = rng.random(n) < 1 / (1 + np.exp(-true_logit))
    return r, b, w, total, won, 1 / (1 + np.exp(-true_logit))


def test_finished_states():
    beta = np.zeros(len(winprob.features([10], [10], [5], [120])[0]))
    p = winprob.predict(beta, r=[0, -3, 5, 5, 5], b=[3, 0, 0, 10, 10], w=[2, 4, 3, 0, 5], total=[120] * 5)
    assert list(p[:4]) == [1.0, 1.0, 0.0, 0.0]   # target reached; out of balls; all out
    assert 0 < p[4] < 1                           # live state goes through the model


def test_recovers_a_known_model():
    r, b, w, total, won, truth = _synthetic()
    beta = winprob.fit(r, b, w, total, won)
    p = winprob.predict(beta, r, b, w, total)
    assert np.abs(p - truth).mean() < 0.03


def test_monotone_in_runs_and_wickets():
    r, b, w, total, won, _ = _synthetic(seed=1)
    beta = winprob.fit(r, b, w, total, won)
    more_runs = winprob.predict(beta, [20, 40, 60], [36] * 3, [6] * 3, [120] * 3)
    more_wkts = winprob.predict(beta, [40] * 3, [36] * 3, [2, 5, 8], [120] * 3)
    assert more_runs[0] > more_runs[1] > more_runs[2]
    assert more_wkts[0] < more_wkts[1] < more_wkts[2]
