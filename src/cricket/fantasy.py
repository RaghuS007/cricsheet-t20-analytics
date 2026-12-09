"""Fantasy XI picker.

Start from the highest projections, at most `max_per_team` from one side; then, while a role
minimum is unmet (keepers, then bowlers), swap in the best unpicked player with that role for the
lowest-projected picked player whose removal keeps every rule. Captain = highest projection
(points x2), vice-captain = next (x1.5), as in common fantasy games.
"""

from __future__ import annotations

import pandas as pd


def pick_xi(players: pd.DataFrame, size: int = 11, max_per_team: int = 7,
            min_keepers: int = 1, min_bowlers: int = 3) -> pd.DataFrame:
    """players: columns player_key, team, proj, is_keeper, is_bowler. Returns the picked rows,
    best first, with `captaincy` ("C", "VC" or "") and `counted` (projection x multiplier).
    Role minimums are best effort: if the squads cannot meet one, the XI is returned without it."""
    p = players.sort_values("proj", ascending=False).reset_index(drop=True)
    picked: list[int] = []
    for i, team in p.team.items():
        if len(picked) < size and (p.team[picked] == team).sum() < max_per_team:
            picked.append(i)

    def count(col: str) -> int:
        return int(p.loc[picked, col].sum())

    for col, minimum in (("is_keeper", min_keepers), ("is_bowler", min_bowlers)):
        while count(col) < minimum:
            swapped = False
            for y in p.index[p[col] & ~p.index.isin(picked)]:          # best candidate first
                for x in sorted(picked, key=lambda i: p.proj[i]):       # cheapest removal first
                    if p.loc[x, col]:
                        continue
                    if p.is_keeper[x] and count("is_keeper") <= min_keepers:
                        continue
                    if p.is_bowler[x] and count("is_bowler") <= min_bowlers:
                        continue
                    if p.team[y] != p.team[x] and (p.team[picked] == p.team[y]).sum() >= max_per_team:
                        continue
                    picked[picked.index(x)] = y
                    swapped = True
                    break
                if swapped:
                    break
            if not swapped:
                break
    xi = p.loc[picked].sort_values("proj", ascending=False).reset_index(drop=True)
    xi["captaincy"] = ["C", "VC"][: len(xi)] + [""] * max(0, len(xi) - 2)
    xi["counted"] = xi.proj * xi.captaincy.map({"C": 2.0, "VC": 1.5, "": 1.0})
    return xi
