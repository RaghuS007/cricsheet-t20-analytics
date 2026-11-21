"""English Wikipedia: fetch article wikitext via the MediaWiki API (batched, 50 titles/request)
and extract {{Infobox cricketer}} fields. Only the infobox is used, so no article prose is
stored. Infobox facts are attributed to Wikipedia (CC BY-SA) via source_url in the warehouse.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote

import mwparserfromhell

from cricket.enrich import normalize as nz
from cricket.enrich.http import PoliteHttp

log = logging.getLogger(__name__)

_REF_RE = re.compile(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>", re.S | re.I)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_BIRTH_TEMPLATES = {"birth date and age", "birth date", "bda", "dob", "birth-date and age",
                    "birth date and age2"}


@dataclass
class Infobox:
    title: str
    revid: int | None
    batting_raw: str | None = None
    bowling_raw: str | None = None
    role_raw: str | None = None
    country_raw: str | None = None
    birth_date: date | None = None
    batting_hand: str | None = None
    bowling_arm: str | None = None
    bowling_type: str | None = None
    bowling_style: str | None = None
    playing_role: str | None = None
    playing_role_detail: str | None = None

    @property
    def source_url(self) -> str:
        return "https://en.wikipedia.org/wiki/" + quote(self.title.replace(" ", "_"))


def _plain(value: mwparserfromhell.wikicode.Wikicode) -> str | None:
    text = value.strip_code(normalize=True, collapse=True)
    text = re.sub(r"\s+", " ", text).strip(" ,;")
    return text or None


def _birth_date(value: mwparserfromhell.wikicode.Wikicode) -> date | None:
    for t in value.filter_templates():
        if str(t.name).strip().lower() in _BIRTH_TEMPLATES:
            nums = [str(p.value).strip() for p in t.params if not p.showkey][:3]
            if len(nums) == 3 and all(n.isdigit() for n in nums):
                try:
                    return date(int(nums[0]), int(nums[1]), int(nums[2]))
                except ValueError:
                    return None
    return nz.parse_plain_date(_plain(value))


def parse_infobox(title: str, revid: int | None, wikitext: str) -> Infobox | None:
    """Return parsed fields of the first {{Infobox cricketer...}}, or None if absent."""
    text = _COMMENT_RE.sub("", _REF_RE.sub("", wikitext))
    code = mwparserfromhell.parse(text)
    box = next((t for t in code.filter_templates(recursive=False)
                if str(t.name).strip().lower().startswith("infobox cricketer")), None)
    if box is None:
        return None

    def field(name: str):
        return box.get(name).value if box.has(name) else None

    ib = Infobox(title=title, revid=revid)
    for attr, name in (("batting_raw", "batting"), ("bowling_raw", "bowling"),
                       ("role_raw", "role"), ("country_raw", "country")):
        v = field(name)
        setattr(ib, attr, _plain(v) if v is not None else None)
    bd = field("birth_date")
    ib.birth_date = _birth_date(bd) if bd is not None else None

    ib.batting_hand = nz.batting_hand(ib.batting_raw)
    b = nz.bowling(ib.bowling_raw)
    ib.bowling_arm, ib.bowling_type, ib.bowling_style = b.arm, b.type, b.style
    ib.playing_role, ib.playing_role_detail = nz.playing_role(ib.role_raw)
    return ib


def fetch_infoboxes(http: PoliteHttp, api_url: str, titles: list[str], *, batch_size: int = 50,
                    maxlag: int = 5) -> dict[str, Infobox | None]:
    """Map each requested title -> parsed infobox (None if missing/no infobox). Follows redirects."""
    out: dict[str, Infobox | None] = {}
    uniq = list(dict.fromkeys(t for t in titles if t))
    for i in range(0, len(uniq), batch_size):
        batch = uniq[i : i + batch_size]
        data = http.get_json(api_url, {
            "action": "query", "prop": "revisions", "rvprop": "content|ids", "rvslots": "main",
            "titles": "|".join(batch), "redirects": 1, "format": "json", "formatversion": 2,
            "maxlag": maxlag,
        })
        q = data.get("query", {})
        # requested title -> final title, through normalisation and redirects
        alias = {n["from"]: n["to"] for n in q.get("normalized", [])}
        redirects = {r["from"]: r["to"] for r in q.get("redirects", [])}
        pages = {p["title"]: p for p in q.get("pages", [])}
        for t in batch:
            final = redirects.get(alias.get(t, t), alias.get(t, t))
            page = pages.get(final)
            if not page or page.get("missing") or not page.get("revisions"):
                out[t] = None
                continue
            rev = page["revisions"][0]
            out[t] = parse_infobox(final, rev.get("revid"), rev["slots"]["main"].get("content", ""))
        log.info("wikipedia: %d/%d titles fetched", min(i + batch_size, len(uniq)), len(uniq))
    return out
