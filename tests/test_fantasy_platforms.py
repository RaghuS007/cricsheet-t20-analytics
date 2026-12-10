"""cricket.fantasy_platforms: platform scoring, the exact XI picker and grand-league teams."""

from itertools import combinations

import numpy as np
import pandas as pd

from cricket.fantasy_platforms import PLATFORMS, TeamRules, best_team, grand_league_teams, project, score

ZERO = dict(runs=0, balls_faced=0, fours=0, sixes=0, is_duck=False, legal_balls=0, runs_conceded=0, wickets=0,
            maidens=0, lbw_bowled=0, dot_balls_bowled=0, catches=0, stumpings=0, run_outs_direct=0,
            run_outs_shared_all=0, is_bowler=False)


def row(**kw):
    return pd.DataFrame([{**ZERO, **kw}])


def test_my11circle_batting_and_bowling():
    s = PLATFORMS["My11Circle"].scoring
    # 52 off 30 (4 fours, 3 sixes): 52 + 16 + 18 + 8 (50 bonus, highest only) + 6 (SR 173) + 4 (XI)
    assert score(row(runs=52, balls_faced=30, fours=4, sixes=3), s).iloc[0] == 104
    # 3/20 in 4 overs, one bowled, 10 dots: 90 + 8 + 10 + 4 (haul) + 4 (economy 5) + 4 (XI)
    assert score(row(legal_balls=24, runs_conceded=20, wickets=3, lbw_bowled=1, dot_balls_bowled=10,
                     is_bowler=True), s).iloc[0] == 120


def test_duck_and_strike_rate_exemptions():
    s = PLATFORMS["Dream11"].scoring
    assert score(row(is_duck=True, balls_faced=3), s).iloc[0] == 4 - 2           # batter: duck penalty
    assert score(row(is_duck=True, balls_faced=3, is_bowler=True), s).iloc[0] == 4  # bowler exempt
    assert score(row(runs=5, balls_faced=12, is_bowler=True), s).iloc[0] == 4 + 5   # no SR penalty for bowlers


def players(n=13, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"player_key": [f"p{i}" for i in range(n)], "player": [f"P{i}" for i in range(n)],
                         "team": ["A"] * (n // 2) + ["B"] * (n - n // 2),
                         "role": (["WK", "BAT", "AR", "BOWL"] * n)[:n],
                         "credits": rng.choice([8.0, 9.0, 10.0], n), "proj": rng.normal(40, 15, n)})


def brute(p, rules):
    best = -1e9
    for xi in combinations(range(len(p)), rules.size):
        x = p.iloc[list(xi)]
        if x.credits.sum() > rules.budget or x.team.value_counts().max() > rules.max_per_side:
            continue
        if any(not (rules.role_min[r] <= (x.role == r).sum() <= rules.role_max[r]) for r in rules.role_min):
            continue
        v = np.sort(x.proj.to_numpy())[::-1]
        best = max(best, v.sum() + v[0] + 0.5 * v[1])
    return best


def test_best_team_matches_brute_force_and_keeps_rules():
    p = players()
    rules = TeamRules(budget=95, max_per_side=6)
    xi = best_team(p, rules)
    assert len(xi) == 11 and xi.credits.sum() <= 95 and xi.team.value_counts().max() <= 6
    assert np.isclose(xi.counted.sum(), brute(p, rules))
    assert list(xi.captaincy[:2]) == ["C", "VC"]


def test_best_team_empty_when_nothing_fits():
    assert best_team(players(), TeamRules(budget=50)).empty


def test_grand_league_teams_are_distinct_and_cover_more():
    p = players(14, seed=1)
    draws = np.random.default_rng(2).normal(p.proj.to_numpy(), 25, (60, len(p)))
    teams = grand_league_teams(p, draws, TeamRules(max_per_side=8), n_teams=4)
    keys = {(tuple(sorted(t["xi"].player_key)), tuple(t["xi"].captaincy)) for t in teams}
    assert len(teams) == 4 and len(keys) == 4
    cov = [t["covered"] for t in teams]
    assert cov == sorted(cov) and cov[-1] >= teams[0]["hit"]


def test_project_weights_recent_and_same_competition():
    h = pd.DataFrame({"player_key": ["a"] * 4, "start_date": pd.to_datetime(
        ["2026-01-01", "2026-01-01", "2025-01-01", "2020-01-01"]),
        "competition_short_name": ["IPL", "BBL", "BBL", "IPL"], "pts": [60.0, 30.0, 30.0, 999.0]})
    proj, draws = project(h, ["a", "b"], "IPL", "2026-01-02", n_sims=50)
    # the 2020 match is outside 3 years; IPL counts double; the 2025 match counts half (a year older)
    assert np.isclose(proj.proj[0], (2 * 60 + 30 + 0.5 * 30) / 3.5, atol=0.2)
    assert np.isnan(proj.proj[1]) and np.isnan(draws[:, 1]).all() and set(draws[:, 0]) <= {60.0, 30.0}
