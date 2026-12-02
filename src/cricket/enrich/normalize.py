"""Normalise free-text cricket attributes (Wikipedia infobox / Wikidata labels) into categories.

    batting_hand : right | left
    bowling      : arm (right|left), type (pace|spin), style (canonical label)
    playing_role : batter | bowler | all-rounder | wicket-keeper  (+ a detail label)

Rules are ordered and deliberately conservative: unknown text -> None, never a guess.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

# Ordered: earlier, more specific patterns win. (regex, implied arm or None, type, canonical style)
_BOWLING_RULES: list[tuple[str, str | None, str, str]] = [
    (r"(?:slow )?left[- ]arm (?:unorthodox|wrist|chinaman)|chinaman", "left", "spin", "Left-arm wrist-spin"),
    (r"(?:slow )?left[- ]arm orthodox|\borthodox\b", "left", "spin", "Left-arm orthodox"),
    (r"leg[- ]?(?:break|spin)|googly|wrist[- ]spin", None, "spin", "leg-break"),
    (r"off[- ]?(?:break|spin)|finger[- ]spin", None, "spin", "off-break"),
    (r"fast[- ]medium|medium[- ]fast", None, "pace", "fast-medium"),
    (r"\bfast\b|\bpace\b|\bseam", None, "pace", "fast"),
    (r"medium|slow[- ]medium", None, "pace", "medium"),
    (r"\bspin\b|slow", None, "spin", "spin"),
]


@dataclass(frozen=True)
class Bowling:
    arm: str | None
    type: str | None
    style: str | None


def clean_text(s: str | None) -> str:
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def batting_hand(text: str | None) -> str | None:
    t = clean_text(text)
    if not t:
        return None
    left, right = "left" in t, "right" in t
    if left and not right:
        return "left"
    if right and not left:
        return "right"
    return None  # both or neither: ambiguous


def bowling(text: str | None) -> Bowling:
    t = clean_text(text)
    if not t or t in {"-", "—", "none", "n/a", "did not bowl"}:
        return Bowling(None, None, None)
    explicit_arm = "left" if re.search(r"left[- ]arm|\bsla\b", t) else (
        "right" if re.search(r"right[- ]arm", t) else None)
    # The FIRST pattern found in the text is the primary style ("medium, off break" -> medium).
    best: tuple[int, int] | None = None
    for idx, (rx, _, _, _) in enumerate(_BOWLING_RULES):
        m = re.search(rx, t)
        if m and (best is None or (m.start(), idx) < best):
            best = (m.start(), idx)
    if best is None:
        return Bowling(explicit_arm, None, None)
    _, implied_arm, btype, style = _BOWLING_RULES[best[1]]
    arm = implied_arm or explicit_arm or ("right" if style in {"leg-break", "off-break"} else None)
    if style in {"leg-break", "off-break", "fast", "fast-medium", "medium", "spin"}:
        style = f"{(arm or 'unknown-arm').capitalize()}-arm {style}"
    return Bowling(arm, btype, style)


def playing_role(text: str | None) -> tuple[str | None, str | None]:
    """-> (role, detail). detail keeps nuance such as 'batting all-rounder'."""
    t = clean_text(text)
    if not t:
        return None, None
    if "wicket" in t or "keeper" in t or re.search(r"\bwk\b", t):
        return "wicket-keeper", "wicket-keeper batter" if "bat" in t else "wicket-keeper"
    if "all-rounder" in t or "allrounder" in t or "all rounder" in t:
        detail = ("bowling all-rounder" if "bowling" in t
                  else "batting all-rounder" if "batting" in t else "all-rounder")
        return "all-rounder", detail
    if "bowler" in t or "bowling" in t:
        return "bowler", "bowler"
    if any(k in t for k in ("batter", "batsman", "batswoman", "batting", "opening", "top-order",
                            "top order", "middle-order", "middle order")):
        return "batter", "batter"
    return None, None


_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], start=1)}


def parse_plain_date(text: str | None) -> date | None:
    """'5 November 1988', 'November 5, 1988', '1988-11-05' -> date."""
    t = clean_text(text)
    if not t:
        return None
    try:
        if m := re.search(r"(\d{4})-(\d{2})-(\d{2})", t):
            return date(int(m[1]), int(m[2]), int(m[3]))
        m = re.search(r"(\d{1,2}) ([a-z]+),? (\d{4})", t)
        if m and (mon := _MONTHS.get(m[2])) is not None:
            return date(int(m[3]), mon, int(m[1]))
        m = re.search(r"([a-z]+) (\d{1,2}),? (\d{4})", t)
        if m and (mon := _MONTHS.get(m[1])) is not None:
            return date(int(m[3]), mon, int(m[2]))
    except ValueError:
        return None
    return None
