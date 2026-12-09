"""cricket.form: rolling form lines and the shrunk next-10 forecast."""

import numpy as np
import pandas as pd

from cricket.form import expected_next, form_lines


def test_form_lines_rolling_and_career():
    # 12 innings: 10 at exactly average, then two at double
    num = pd.Series([10.0] * 10 + [20.0, 20.0])
    den = pd.Series([10.0] * 12)
    d = form_lines(num, den, n=10)
    assert d.last_n.iloc[:9].isna().all() and d.last_n.iloc[9] == 100
    assert np.isclose(d.last_n.iloc[11], 120)            # last 10 = 8 x 10 + 2 x 20 over 100
    assert np.isclose(d.career.iloc[11], 100 * 140 / 120)


def test_expected_next_keeps_only_part_of_the_streak():
    assert np.isclose(expected_next(100, 140, "t20"), 106)
    assert np.isclose(expected_next(100, 60, "test"), 90)
