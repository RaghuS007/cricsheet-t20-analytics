"""cricket.scouting: regressed indexes and nearest-player search."""

import numpy as np
import pandas as pd

from cricket.scouting import regressed_index, similar


def test_regressed_index_shrinks_small_samples_more():
    # both scored 50% above expectation; the 1,000-ball record keeps more of it
    small = regressed_index(150, 100, 100, k=100)
    big = regressed_index(1500, 1000, 1000, k=100)
    assert np.isclose(small, 125) and big > small and big < 150


def test_regressed_index_lower_is_better():
    # conceded 80 where 100 was expected over 100 balls: economy index above 100
    assert regressed_index(80, 100, 100, k=0, higher_is_better=False) == 125.0


def test_similar_finds_the_nearest_profile():
    p = pd.DataFrame({"sr": [150, 148, 110, 100], "share_death": [0.6, 0.55, 0.1, 0.2]},
                     index=["ref", "twin", "anchor", "other"])
    d = similar(p, "ref", ["twin", "anchor", "other", "ref"], n=2)
    assert len(d) == 2 and d.index[0] == "twin" and "ref" not in d.index
