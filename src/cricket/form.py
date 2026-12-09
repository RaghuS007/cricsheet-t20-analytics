"""Form helpers: a player's last-n-innings index against their career line.

How much of a hot or cold streak lasts was measured on this warehouse (men's T20, ODI and Test,
women's T20; players with 30+ innings, non-overlapping blocks): the next 10 innings were predicted
from the career to date and the last 10. Against the context average, about 15% of the gap between
the last 10 and the career carried into the next 10 for strike-rate and economy indexes (about 25%
in Tests); for the average index and for wickets almost none of it did (under 5%).
"""

from __future__ import annotations

import pandas as pd

CARRY = {"t20": 0.15, "odi": 0.15, "test": 0.25}


def form_lines(num: pd.Series, den: pd.Series, n: int = 10) -> pd.DataFrame:
    """Per innings (in date order): index = 100 x num / den over the last n innings, and over the
    career to date. The last-n line starts at the n-th innings."""
    num, den = num.reset_index(drop=True).astype(float), den.reset_index(drop=True).astype(float)
    last = 100 * num.rolling(n).sum() / den.rolling(n).sum()
    career = 100 * num.cumsum() / den.cumsum()
    return pd.DataFrame({"last_n": last, "career": career})


def expected_next(career, last, match_format: str = "t20"):
    """Best guess for the next 10 innings: the career index plus the share of the recent gap that
    has lasted historically."""
    return career + CARRY[match_format] * (last - career)
