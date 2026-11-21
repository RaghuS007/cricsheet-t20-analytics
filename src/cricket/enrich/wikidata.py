"""Wikidata (CC0) via SPARQL and the search API.

Properties used (verified against live data):
  P2697 ESPNcricinfo player ID   P2698 CricketArchive player ID   P106 occupation (Q12299841 = cricketer)
  P569 date of birth (+precision) P21 sex or gender  P27 country of citizenship  P1532 country for sport
  P2545 bowling style  P741 playing hand  P413 position played (cricket values: batter/bowler/...)
Coverage (measured Nov 2026): DOB on ~97% of items with a Cricinfo ID, but bowling style on
~4% and playing hand on <0.1%. So style and hand come mainly from Wikipedia infoboxes.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import unquote

from cricket.enrich import normalize as nz
from cricket.enrich.http import PoliteHttp

log = logging.getLogger(__name__)

CRICKETER = "Q12299841"
_SPARQL_HEADERS_FORMAT = "json"


@dataclass
class WikidataPerson:
    qid: str
    label: str | None = None
    aliases: set[str] = field(default_factory=set)
    dob: date | None = None
    dob_precision: int | None = None
    dob_conflict: bool = False
    gender: str | None = None
    citizenships: set[str] = field(default_factory=set)
    sport_countries: set[str] = field(default_factory=set)
    bowling_styles: set[str] = field(default_factory=set)
    playing_hands: set[str] = field(default_factory=set)
    positions: set[str] = field(default_factory=set)
    cricinfo_ids: set[str] = field(default_factory=set)
    is_cricketer: bool = False
    enwiki_title: str | None = None

    # normalised views ------------------------------------------------------------------------
    @property
    def batting_hand(self) -> str | None:
        hands = {nz.batting_hand(h) for h in self.playing_hands} - {None}
        return hands.pop() if len(hands) == 1 else None

    @property
    def bowling(self) -> nz.Bowling:
        styles = sorted(self.bowling_styles)
        return nz.bowling(styles[0]) if styles else nz.Bowling(None, None, None)

    @property
    def role(self) -> tuple[str | None, str | None]:
        roles = [nz.playing_role(p) for p in sorted(self.positions)]
        roles = [r for r in roles if r[0]]
        return roles[0] if len(roles) == 1 else (None, None)  # several cricket roles -> ambiguous


def _sparql(http: PoliteHttp, url: str, query: str) -> list[dict]:
    data = http.post_json(url, {"query": query, "format": _SPARQL_HEADERS_FORMAT})
    return data["results"]["bindings"]


def _qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def fetch_id_map(http: PoliteHttp, sparql_url: str) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """All Wikidata items carrying a Cricinfo or CricketArchive ID, in two cheap queries.
    Joining locally is far kinder to the endpoint than one lookup per player."""
    cricinfo: dict[str, set[str]] = defaultdict(set)
    archive: dict[str, set[str]] = defaultdict(set)
    for prop, target in (("P2697", cricinfo), ("P2698", archive)):
        rows = _sparql(http, sparql_url, f"SELECT ?item ?id WHERE {{ ?item wdt:{prop} ?id . }}")
        for r in rows:
            target[r["id"]["value"].strip()].add(_qid(r["item"]["value"]))
        log.info("wikidata %s map: %d ids", prop, len(target))
    return dict(cricinfo), dict(archive)


def fetch_people(http: PoliteHttp, sparql_url: str, qids: list[str], *, batch_size: int = 200
                 ) -> dict[str, WikidataPerson]:
    out: dict[str, WikidataPerson] = {}
    uniq = sorted(set(qids))
    for i in range(0, len(uniq), batch_size):
        values = " ".join(f"wd:{q}" for q in uniq[i : i + batch_size])
        query = f"""
        SELECT ?item ?itemLabel ?alias ?dob ?prec ?genderLabel ?citLabel ?sportLabel ?bowlLabel
               ?handLabel ?posLabel ?cid ?article ?isCricketer WHERE {{
          VALUES ?item {{ {values} }}
          BIND(EXISTS {{ ?item wdt:P106 wd:{CRICKETER} }} AS ?isCricketer)
          OPTIONAL {{ ?item skos:altLabel ?alias . FILTER(lang(?alias) = "en") }}
          OPTIONAL {{ ?item p:P569/psv:P569 [ wikibase:timeValue ?dob ; wikibase:timePrecision ?prec ] }}
          OPTIONAL {{ ?item wdt:P21 ?gender }}
          OPTIONAL {{ ?item wdt:P27 ?cit }}
          OPTIONAL {{ ?item wdt:P1532 ?sport }}
          OPTIONAL {{ ?item wdt:P2545 ?bowl }}
          OPTIONAL {{ ?item wdt:P741 ?hand }}
          OPTIONAL {{ ?item wdt:P413 ?pos }}
          OPTIONAL {{ ?item wdt:P2697 ?cid }}
          OPTIONAL {{ ?article schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> }}
          SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
        }}"""
        dobs: dict[str, set[tuple[str, int]]] = defaultdict(set)
        for r in _sparql(http, sparql_url, query):
            q = _qid(r["item"]["value"])
            p = out.setdefault(q, WikidataPerson(qid=q))

            def v(k: str, row: dict = r) -> str | None:
                return row[k]["value"] if k in row else None
            p.label = p.label or v("itemLabel")
            p.is_cricketer = p.is_cricketer or v("isCricketer") == "true"
            for attr, key in (("aliases", "alias"), ("citizenships", "citLabel"),
                              ("sport_countries", "sportLabel"), ("bowling_styles", "bowlLabel"),
                              ("playing_hands", "handLabel"), ("positions", "posLabel"),
                              ("cricinfo_ids", "cid")):
                if (val := v(key)) and not val.startswith("http"):  # unlabeled items come back as URIs
                    getattr(p, attr).add(val)
            if (g := v("genderLabel")) and not g.startswith("http"):
                p.gender = g
            if v("article"):
                p.enwiki_title = unquote(v("article").rsplit("/wiki/", 1)[-1]).replace("_", " ")
            if v("dob") and v("prec"):
                dobs[q].add((v("dob")[:10], int(v("prec"))))
        for q, vals in dobs.items():
            _set_dob(out[q], vals)
        log.info("wikidata details: %d/%d items", min(i + batch_size, len(uniq)), len(uniq))
    return out


def _set_dob(p: WikidataPerson, vals: set[tuple[str, int]]) -> None:
    """Prefer day precision (11). Several distinct day-precision dates -> conflict, keep none."""
    day = {d for d, prec in vals if prec >= 11}
    if len(day) > 1:
        p.dob_conflict = True
        return
    if day:
        y, m, d = (int(x) for x in day.pop().split("-"))
        p.dob, p.dob_precision = date(y, m, d), 11
        return
    best = max(vals, key=lambda t: t[1])
    if best[1] >= 9 and not best[0].startswith("-"):  # year precision: keep year only
        p.dob, p.dob_precision = date(int(best[0][:4]), 1, 1), best[1]


def search_cricketers(http: PoliteHttp, api_url: str, surname: str, *, limit: int = 20,
                      maxlag: int = 5) -> list[str]:
    """Candidate QIDs: items with occupation=cricketer whose text matches the surname
    (CirrusSearch `haswbstatement`), so 'C Howell' is only compared against cricketers."""
    data = http.get_json(api_url, {
        "action": "query", "list": "search", "format": "json", "formatversion": 2,
        "srsearch": f"{surname} haswbstatement:P106={CRICKETER}", "srlimit": limit,
        "srnamespace": 0, "maxlag": maxlag,
    })
    return [h["title"] for h in data.get("query", {}).get("search", []) if h["title"].startswith("Q")]
