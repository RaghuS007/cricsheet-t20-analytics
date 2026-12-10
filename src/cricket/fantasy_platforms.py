"""T20 fantasy scoring and team rules for the big platforms, and the team picker.

Scoring (checked December 2026):
  * My11Circle: the official points page (my11circle.com/points-system.html, "from 17 April 2025").
  * Dream11: the official page's batting and bowling values (seen in its search listing; the page itself
    returned errors when read). Fielding values, the strike-rate and economy bands and the minimums
    are assumed to match My11Circle, which used the same values everywhere they could be compared.
  * IPL Fantasy: the official site could not be read and secondary sources disagree; the values are
    the long-standing classic T20 scoring. Unverified.
Not stated anywhere we could read: whether milestone bonuses add up (25 + 50 + ...) or only the
highest counts. Highest only is assumed. Team rules (players per side, roles) were not confirmed for
any platform, so the app lets the user change them.

Picker: every possible XI is checked (exact, no solver needed): 22 players give 705,432 teams.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

import numpy as np
import pandas as pd

ROLES = ("WK", "BAT", "AR", "BOWL")


@dataclass(frozen=True)
class Scoring:
    run: float = 1
    four: float = 4
    six: float = 6
    milestones: tuple[tuple[int, float], ...] = ((25, 4), (50, 8), (75, 12), (100, 16))  # highest only
    duck: float = -2
    duck_exempts_bowlers: bool = True
    sr_min_balls: int = 10
    sr_min_runs: int = 20                      # strike-rate points apply with min_balls OR min_runs
    sr_bands: tuple[tuple[float, float, float], ...] = (   # [lo, hi) strike rate -> points
        (0, 50, -6), (50, 60, -4), (60, 70, -2), (130, 150, 2), (150, 170, 4), (170, 1e9, 6))
    sr_exempts_bowlers: bool = False
    dot: float = 1
    wicket: float = 30
    lbw_bowled: float = 8
    hauls: tuple[tuple[int, float], ...] = ((3, 4), (4, 8), (5, 12))    # highest only
    maiden: float = 12
    econ_min_balls: int = 12
    econ_bands: tuple[tuple[float, float, float], ...] = (  # [lo, hi) economy -> points
        (0, 5, 6), (5, 6, 4), (6, 7, 2), (10, 11, -2), (11, 12, -4), (12, 1e9, -6))
    catch: float = 8
    three_catches: float = 4
    stumping: float = 12
    run_out_direct: float = 12
    run_out_shared: float = 6
    xi: float = 4


@dataclass(frozen=True)
class TeamRules:
    size: int = 11
    budget: float = 100.0
    max_per_side: int = 10
    role_min: dict = field(default_factory=lambda: {r: 1 for r in ROLES})
    role_max: dict = field(default_factory=lambda: {r: 8 for r in ROLES})
    captain: float = 2.0
    vice_captain: float = 1.5


@dataclass(frozen=True)
class Platform:
    name: str
    scoring: Scoring
    team: TeamRules
    note: str


CLASSIC = Scoring(four=1, six=2, milestones=((30, 4), (50, 8), (100, 16)), sr_min_runs=10**9, dot=0, wicket=25,
                  hauls=((3, 4), (4, 8), (5, 16)), sr_exempts_bowlers=True,
                  econ_bands=((0, 5, 6), (5, 6, 4), (6, 7.01, 2), (10, 11, -2), (11, 12, -4), (12, 1e9, -6)))

PLATFORMS = {
    "Dream11": Platform("Dream11", Scoring(sr_exempts_bowlers=True), TeamRules(max_per_side=10),
                        "Batting and bowling points from Dream11's points page; fielding, strike-rate and economy "
                        "bands assumed the same as My11Circle. Team rules: check in the app."),
    "My11Circle": Platform("My11Circle", Scoring(), TeamRules(max_per_side=10),
                           "Points from My11Circle's official page (from 17 April 2025). "
                           "Team rules: check in the app."),
    "IPL Fantasy": Platform("IPL Fantasy", CLASSIC,
                            TeamRules(max_per_side=7, role_min={"WK": 1, "BAT": 3, "AR": 1, "BOWL": 3},
                                      role_max={"WK": 4, "BAT": 6, "AR": 4, "BOWL": 6}),
                            "Unverified: the official site could not be read. Classic T20 points; check the points "
                            "and team rules in the app."),
}


def _band(values: pd.Series, bands) -> pd.Series:
    out = pd.Series(0.0, index=values.index)
    for lo, hi, pts in bands:
        out = out.mask((values >= lo) & (values < hi), pts)
    return out


def _highest(values: pd.Series, steps) -> pd.Series:
    out = pd.Series(0.0, index=values.index)
    for threshold, pts in steps:            # ascending: a higher step overwrites a lower one
        out = out.mask(values >= threshold, pts)
    return out


def score(m: pd.DataFrame, s: Scoring) -> pd.Series:
    """Fantasy points per player-match row. Needs the mart_fantasy_points input columns plus
    `is_bowler` (role, for the duck and strike-rate exemptions)."""
    bowler = m.is_bowler.astype(bool)
    bat = s.run * m.runs + s.four * m.fours + s.six * m.sixes + _highest(m.runs, s.milestones)
    bat += np.where(m.is_duck.astype(bool) & ~(bowler & s.duck_exempts_bowlers), s.duck, 0)
    qualifies = (m.balls_faced >= s.sr_min_balls) | (m.runs >= s.sr_min_runs)
    if s.sr_exempts_bowlers:
        qualifies &= ~bowler
    sr = 100 * m.runs / m.balls_faced.where(m.balls_faced > 0)
    bat += _band(sr.fillna(0), s.sr_bands).where(qualifies & m.balls_faced.gt(0), 0)
    econ = 6 * m.runs_conceded / m.legal_balls.where(m.legal_balls > 0)
    bowl = (s.wicket * m.wickets + s.lbw_bowled * m.lbw_bowled + s.maiden * m.maidens
            + s.dot * m.dot_balls_bowled + _highest(m.wickets, s.hauls)
            + _band(econ.fillna(0), s.econ_bands).where(m.legal_balls >= s.econ_min_balls, 0))
    field_ = (s.catch * m.catches + np.where(m.catches >= 3, s.three_catches, 0) + s.stumping * m.stumpings
              + s.run_out_direct * m.run_outs_direct + s.run_out_shared * m.run_outs_shared_all)
    return bat + bowl + field_ + s.xi


# --- team picker ----------------------------------------------------------------------------

def _feasible(players: pd.DataFrame, rules: TeamRules) -> tuple[np.ndarray, pd.DataFrame]:
    """All XIs that keep the rules, as row-index arrays into `p` (players sorted by projection,
    best first, so each XI's first two indices are its captain and vice-captain)."""
    p = players.sort_values("proj", ascending=False).reset_index(drop=True)
    n = len(p)
    if n < rules.size:
        return np.empty((0, rules.size), dtype=np.int16), p
    combos = np.fromiter((i for c in combinations(range(n), rules.size) for i in c), dtype=np.int16)
    combos = combos.reshape(-1, rules.size)
    ok = p.credits.to_numpy(float)[combos].sum(1) <= rules.budget + 1e-9
    teams = pd.factorize(p.team)[0]
    for t in np.unique(teams):
        ok &= (teams[combos] == t).sum(1) <= rules.max_per_side
    roles = p.role.to_numpy()
    for r in ROLES:
        k = (roles[combos] == r).sum(1)
        ok &= (k >= rules.role_min.get(r, 0)) & (k <= rules.role_max.get(r, rules.size))
    return combos[ok], p


def _team_value(pts: np.ndarray, combos: np.ndarray, rules: TeamRules) -> np.ndarray:
    """Points of each XI with the best two (by these points) as captain and vice-captain."""
    v = pts[combos]
    top2 = -np.partition(-v, 1, axis=1)[:, :2]
    return v.sum(1) + (rules.captain - 1) * top2[:, 0] + (rules.vice_captain - 1) * top2[:, 1]


def best_team(players: pd.DataFrame, rules: TeamRules) -> pd.DataFrame:
    """players: player_key, player, team, role (WK/BAT/AR/BOWL), credits, proj. The XI with the most
    projected points (captain = highest projection x2, vice-captain = next x1.5). Empty if none fits."""
    combos, p = _feasible(players, rules)
    if not len(combos):
        return p.iloc[0:0]
    best = combos[np.argmax(_team_value(p.proj.to_numpy(float), combos, rules))]
    return _label(p.loc[sorted(best)], rules)


def _label(xi: pd.DataFrame, rules: TeamRules, captain=None, vice=None) -> pd.DataFrame:
    xi = xi.sort_values("proj", ascending=False).reset_index(drop=True)
    c = captain if captain is not None else xi.player_key.iloc[0]
    vc = vice if vice is not None else xi.player_key.iloc[1]
    xi["captaincy"] = np.select([xi.player_key == c, xi.player_key == vc], ["C", "VC"], "")
    xi["counted"] = xi.proj * xi.captaincy.map({"C": rules.captain, "VC": rules.vice_captain, "": 1.0})
    return xi


def _values_fixed(draw: np.ndarray, members: np.ndarray, c: np.ndarray, vc: np.ndarray,
                  rules: TeamRules) -> np.ndarray:
    """Points of given XIs (rows of member indices, captain c, vice-captain vc) in one simulation."""
    return (draw[members].sum(1) + (rules.captain - 1) * draw[c] + (rules.vice_captain - 1) * draw[vc])


def grand_league_teams(players: pd.DataFrame, draws: np.ndarray, rules: TeamRules, n_teams: int,
                       near: float = 0.9) -> list[dict]:
    """Teams for a big contest, where only a score near the top pays.
    draws: simulated points, one row per simulation, one column per player (players' row order).
    1. For each simulation, the XI with captain and vice-captain that would have scored most.
    2. Each such team, with its captain and vice-captain fixed, is scored in every simulation; it
       "hits" a simulation when it reaches `near` x that simulation's best possible score.
    3. Teams are chosen greedily so that as many simulations as possible are hit by at least one.
    Returns dicts: `xi` (labelled DataFrame), `hit` (share of simulations this team hits) and
    `covered` (share hit by this team or one chosen before it)."""
    order = players.proj.to_numpy(float).argsort()[::-1]
    combos, p = _feasible(players, rules)
    if not len(combos):
        return []
    draws = draws[:, order]                       # columns follow p (sorted by projection)
    best_val, cands = [], {}
    for d in draws:
        val = _team_value(d, combos, rules)
        i = int(np.argmax(val))
        best_val.append(val[i])
        members = combos[i]
        c, vc = members[np.argsort(-d[members])[:2]]          # the best two in this replay
        cands[(tuple(sorted(members)), int(c), int(vc))] = True
    keys = list(cands)
    members = np.array([k[0] for k in keys])
    c, vc = np.array([k[1] for k in keys]), np.array([k[2] for k in keys])
    scores = np.stack([_values_fixed(d, members, c, vc, rules) for d in draws], axis=1)  # cand x sim
    hits = scores >= near * np.array(best_val)[None, :]
    chosen, covered, results = [], np.zeros(len(draws), bool), []
    for _ in range(min(n_teams, len(keys))):
        gain = (hits & ~covered).sum(1).astype(float) + 1e-6 * scores.mean(1)   # ties: higher mean
        gain[chosen] = -1
        j = int(np.argmax(gain))
        chosen.append(j)
        covered |= hits[j]
        xi = _label(p.loc[list(members[j])], rules, captain=p.player_key[c[j]], vice=p.player_key[vc[j]])
        results.append({"xi": xi, "hit": float(hits[j].mean()), "covered": float(covered.mean())})
    return results


def project(history: pd.DataFrame, players: list, competition: str | None, as_of, n_sims: int = 200,
            seed: int = 0, min_matches: int = 3) -> tuple[pd.DataFrame, np.ndarray]:
    """Projection and simulations from each player's last 3 years (history: player_key, start_date,
    competition_short_name, pts). Matches are weighted by recency (half-life one year) and double in
    `competition`: the best of the methods tried in a 2024-26 backtest (653 men's T20 matches),
    though all were close. Simulations resample the player's own matches with the same weights, so a
    boom-or-bust player keeps their spread. Players with fewer than `min_matches` get no projection.
    Returns (DataFrame player_key, matches, proj) and draws (n_sims x players, NaN where unknown)."""
    as_of = pd.Timestamp(as_of)
    rng = np.random.default_rng(seed)
    rows, draws = [], np.full((n_sims, len(players)), np.nan)
    by_player = {k: g for k, g in history.groupby("player_key")}
    for j, pk in enumerate(players):
        h = by_player.get(pk)
        if h is not None:
            d = pd.to_datetime(h.start_date)
            h = h[(d <= as_of) & (d > as_of - pd.Timedelta(days=3 * 365))]
        if h is None or len(h) < min_matches:
            rows.append({"player_key": pk, "matches": 0 if h is None else len(h), "proj": np.nan})
            continue
        age = (as_of - pd.to_datetime(h.start_date)).dt.days.to_numpy()
        w = 0.5 ** (age / 365) * np.where(h.competition_short_name.to_numpy() == competition, 2.0, 1.0)
        w = w / w.sum()
        pts = h.pts.to_numpy(float)
        rows.append({"player_key": pk, "matches": len(h), "proj": float((w * pts).sum())})
        draws[:, j] = rng.choice(pts, size=n_sims, p=w)
    return pd.DataFrame(rows), draws
