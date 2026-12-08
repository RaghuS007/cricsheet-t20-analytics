"""Win probability for a limited-overs chase.

A logistic regression on the state of the chase before a ball: runs needed, balls left, wickets
in hand, and the balls the chase started with. It knows nothing about the teams, the ground or
the players: two chases in the same state get the same number.

Fitted separately per format and gender (dbt model mart_chase_wp) on every completed chase;
ties, no results and DLS-revised chases are left out of training. The feature set was chosen on
held-out seasons (trained before 2023, tested 2023 on): log loss 0.37-0.41. Men's predictions
were within ~5 points of the actual win rate in every probability decile; women's within ~10-16
points (fewer matches, and more one-sided ones, which a state-only model cannot see).
"""

from __future__ import annotations

import numpy as np

MIN_TRAIN_MATCHES = 200  # fewer completed chases than this -> no model for that format/gender


def features(r, b, w, total) -> np.ndarray:
    """Design matrix for live states (r, b, w > 0). r runs needed, b balls left, w wickets in
    hand, total balls the chase started with."""
    r, b, w, total = (np.asarray(x, dtype=float) for x in (r, b, w, total))
    rpb = np.minimum(r / b, 6.0)       # required runs per ball, capped (beyond 6 it is lost anyway)
    t = b / total                      # share of the chase left
    lr, lb = np.log(r), np.log(b)
    return np.column_stack([np.ones_like(r), rpb, w, t, rpb * w, rpb * t, w * t, rpb ** 2,
                            lr, lb, lr * w / 10, w ** 2 / 10])


def fit(r, b, w, total, won, ridge: float = 1e-3, max_iter: int = 50) -> np.ndarray:
    """Newton-Raphson for ridge-penalised logistic regression. Rows must be live states."""
    X = features(r, b, w, total)
    y = np.asarray(won, dtype=float)
    beta = np.zeros(X.shape[1])
    for _ in range(max_iter):
        p = 1 / (1 + np.exp(-X @ beta))
        hess = X.T @ (X * (p * (1 - p))[:, None]) + ridge * np.eye(X.shape[1])
        step = np.linalg.solve(hess, X.T @ (y - p) - ridge * beta)
        beta += step
        if np.abs(step).max() < 1e-8:
            break
    return beta


def predict(beta: np.ndarray, r, b, w, total) -> np.ndarray:
    """Chasing side's win probability for any state, finished ones included: target reached = 1;
    out of balls or wickets short of it = 0."""
    r, b, w, total = (np.asarray(x, dtype=float) for x in (r, b, w, total))
    out = np.where(r <= 0, 1.0, 0.0)
    live = (r > 0) & (b > 0) & (w > 0)
    if live.any():
        out[live] = 1 / (1 + np.exp(-features(r[live], b[live], w[live], total[live]) @ beta))
    return out
