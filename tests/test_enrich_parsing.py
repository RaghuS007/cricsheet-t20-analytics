from datetime import date

import pytest

from cricket.enrich import normalize as nz
from cricket.enrich.wikipedia import parse_infobox


@pytest.mark.parametrize("text,arm,btype,style", [
    ("Right-arm [[Fast bowling|fast]]", "right", "pace", "Right-arm fast"),
    ("Right-arm fast-medium", "right", "pace", "Right-arm fast-medium"),
    ("Right-arm medium", "right", "pace", "Right-arm medium"),
    ("Right-arm off break", "right", "spin", "Right-arm off-break"),
    ("Leg break googly", "right", "spin", "Right-arm leg-break"),
    ("Slow left-arm orthodox", "left", "spin", "Left-arm orthodox"),
    ("left-arm orthodox spin", "left", "spin", "Left-arm orthodox"),
    ("Left-arm unorthodox spin", "left", "spin", "Left-arm wrist-spin"),
    ("Slow left-arm chinaman", "left", "spin", "Left-arm wrist-spin"),
    ("Left-arm fast-medium", "left", "pace", "Left-arm fast-medium"),
    ("Right-arm medium, off break", "right", "pace", "Right-arm medium"),  # first-mentioned wins
    ("-", None, None, None),
    ("", None, None, None),
])
def test_bowling(text, arm, btype, style):
    b = nz.bowling(text)
    assert (b.arm, b.type, b.style) == (arm, btype, style)


@pytest.mark.parametrize("text,expected", [
    ("Right-handed", "right"), ("Left-handed", "left"), ("left-handedness", "left"),
    ("right-handedness", "right"), ("", None), ("ambidextrous left/right", None),
])
def test_batting_hand(text, expected):
    assert nz.batting_hand(text) == expected


@pytest.mark.parametrize("text,role,detail", [
    ("Top-order batter", "batter", "batter"),
    ("Wicket-keeper-batter", "wicket-keeper", "wicket-keeper batter"),
    ("Bowling All-rounder", "all-rounder", "bowling all-rounder"),
    ("All-rounder", "all-rounder", "all-rounder"),
    ("Bowler", "bowler", "bowler"),
    ("Opening batsman", "batter", "batter"),
    ("WK-Batsman", "wicket-keeper", "wicket-keeper batter"),
    ("forward", None, None),  # non-cricket Wikidata position
])
def test_role(text, role, detail):
    assert nz.playing_role(text) == (role, detail)


def test_plain_dates():
    assert nz.parse_plain_date("5 November 1988") == date(1988, 11, 5)
    assert nz.parse_plain_date("November 5, 1988") == date(1988, 11, 5)
    assert nz.parse_plain_date("1988-11-05") == date(1988, 11, 5)
    assert nz.parse_plain_date("sometime in 1988") is None


BUMRAH = """{{Short description|Indian cricketer}}
{{Infobox cricketer
| name = Jasprit Bumrah
| birth_date = {{Birth date and age|1993|12|6|df=yes}}
| batting = Right-handed
| bowling = Right-arm [[Fast bowling|fast]]{{efn|name=speed|Some sources list fast-medium.<ref name=ca>{{Cite web|title=X|url=https://example.org}}</ref>}}
| role = [[Bowling (cricket)|Bowler]] <!-- hidden comment -->
| country = India
}}
'''Jasprit Bumrah''' is an Indian cricketer."""


def test_parse_infobox_strips_markup_refs_and_footnotes():
    ib = parse_infobox("Jasprit Bumrah", 123, BUMRAH)
    assert ib is not None
    assert ib.birth_date == date(1993, 12, 6)
    assert ib.batting_raw == "Right-handed" and ib.batting_hand == "right"
    assert ib.bowling_raw == "Right-arm fast"
    assert (ib.bowling_arm, ib.bowling_type, ib.bowling_style) == ("right", "pace", "Right-arm fast")
    assert ib.playing_role == "bowler"
    assert ib.country_raw == "India"
    assert ib.source_url == "https://en.wikipedia.org/wiki/Jasprit_Bumrah"


def test_parse_infobox_absent():
    assert parse_infobox("Some Footballer", 1, "{{Infobox football biography|name=X}}") is None
