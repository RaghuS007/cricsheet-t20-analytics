"""cricket.fantasy.pick_xi: best projections within the team cap and role minimums."""

import pandas as pd

from cricket.fantasy import pick_xi


def _squads(keepers=("A1", "B1"), bowlers=("A9", "A10", "A11", "B9", "B10", "B11"), a_bonus=0.0):
    rows = []
    for t in ("A", "B"):
        for n in range(1, 12):
            k = f"{t}{n}"
            rows.append({"player_key": k, "team": t, "proj": 100 - n * 5 + (a_bonus if t == "A" else -0.5),  # no ties
                         "is_keeper": k in keepers, "is_bowler": k in bowlers})
    return pd.DataFrame(rows)


def test_takes_the_best_when_rules_already_hold():
    df = _squads(keepers=("A2",), bowlers=("A3", "A4", "B3"))
    xi = pick_xi(df)
    assert set(xi.player_key) == set(df.nlargest(11, "proj").player_key)


def test_team_cap():
    xi = pick_xi(_squads(a_bonus=60))          # team A far better: capped at 7
    assert (xi.team == "A").sum() == 7 and (xi.team == "B").sum() == 4


def test_forces_a_keeper_and_three_bowlers():
    df = _squads(keepers=("B11",), bowlers=("A11", "B10", "B11"))
    xi = pick_xi(df)
    assert xi.is_keeper.sum() >= 1 and xi.is_bowler.sum() >= 3
    assert {"B11", "A11", "B10"} <= set(xi.player_key)


def test_captain_and_vice_captain_multipliers():
    xi = pick_xi(_squads())
    assert list(xi.captaincy[:3]) == ["C", "VC", ""]
    assert xi.counted[0] == 2 * xi.proj[0] and xi.counted[1] == 1.5 * xi.proj[1]
