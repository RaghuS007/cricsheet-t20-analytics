"""Fuzzy player matching with an explainable confidence score.

Cricsheet names are usually "initials + surname" ("JJ Bumrah", "AB de Villiers"), while
Wikidata labels are full names ("Jasprit Bumrah"). Plain fuzzy ratios score these badly, so
the name score also checks that the surname matches and that the initials agree with the
candidate's given names.

confidence = 0.55*name + 0.15*cricketer + 0.10*gender + 0.10*country + 0.10*dob
  each evidence term is 1 (agrees), 0.5 (unknown) or 0 (disagrees)
hard rules:
  * candidate has a *different* Cricinfo ID than ours -> 0 (provably another person)
  * born too late/early for the player's first match (age < 12 or > 55) -> -0.4
Decision: auto-accept >= auto threshold AND ahead of the runner-up by min_margin;
review >= review threshold; otherwise rejected (kept for audit).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import date

from rapidfuzz import fuzz

from cricket.enrich.wikidata import WikidataPerson

# International team names that differ from the Wikidata country label
_COUNTRY_ALIASES = {
    "west indies": {"jamaica", "trinidad and tobago", "barbados", "guyana", "antigua and barbuda",
                    "saint lucia", "grenada", "dominica", "saint vincent and the grenadines",
                    "saint kitts and nevis", "west indies"},
    "england": {"united kingdom", "england"},
    "scotland": {"united kingdom", "scotland"},
    "wales": {"united kingdom", "wales"},
    "ireland": {"ireland", "united kingdom"},
    "united states of america": {"united states", "united states of america"},
    "uae": {"united arab emirates"},
    "hong kong": {"hong kong", "people's republic of china"},
}


@dataclass(frozen=True)
class PlayerRecord:
    player_key: str
    player_name: str
    unique_name: str | None
    alt_names: tuple[str, ...]
    gender: str | None
    cricinfo_ids: tuple[str, ...]
    cricketarchive_ids: tuple[str, ...]
    first_match_date: date | None
    n_matches: int
    international_teams: tuple[str, ...]

    @property
    def names(self) -> list[str]:
        return [n for n in dict.fromkeys([self.player_name, self.unique_name or "", *self.alt_names]) if n]

    @property
    def surname(self) -> str:
        return _norm(self.player_name).split(" ")[-1]


@dataclass
class ScoredCandidate:
    qid: str
    label: str | None
    score: float
    name_score: float
    cricketer: float
    gender: float
    country: float
    dob: float
    reason: str = ""

    def evidence(self) -> dict:
        return asdict(self)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^\w\s'-]", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def _initials_score(cricsheet_name: str, candidate: str) -> float | None:
    """'JJ Bumrah' vs 'Jasprit Jasbirsingh Bumrah' -> high; 'V Kohli' vs 'Anil Kohli' -> low.
    None when the Cricsheet name is not in "INITIALS Surname" form."""
    raw_tokens = cricsheet_name.split()
    if len(raw_tokens) < 2 or not re.fullmatch(r"[A-Z]{1,4}", raw_tokens[0]):
        return None
    initials = raw_tokens[0].lower()
    rest = _norm(" ".join(raw_tokens[1:]))
    cand = _norm(candidate).split()
    if not cand:
        return 0.0
    # surname = trailing tokens of the candidate with as many words as `rest`
    n = len(rest.split())
    cand_surname, given = " ".join(cand[-n:]), cand[:-n]
    surname_sim = fuzz.ratio(rest, cand_surname) / 100
    given_initials = "".join(t[0] for t in given)
    initials_ok = given_initials.startswith(initials) or (
        len(given_initials) > 0 and initials[0] == given_initials[0])
    exact_initials = given_initials.startswith(initials)
    return surname_sim * (1.0 if exact_initials else 0.85 if initials_ok else 0.4)


def name_similarity(player_names: list[str], candidate_names: list[str]) -> float:
    best = 0.0
    for a in player_names:
        for b in candidate_names:
            if not a or not b:
                continue
            # Initials-form names ("V Kohli") are scored ONLY by the initials-aware rule: a plain
            # fuzzy ratio would rate "V Kohli" vs "Anil Kohli" at ~0.6 on the shared surname.
            init = _initials_score(a, b)
            pair = init if init is not None else fuzz.token_sort_ratio(_norm(a), _norm(b)) / 100
            best = max(best, pair)
            if best >= 1.0:
                return 1.0
    return best


def _country_match(teams: tuple[str, ...], countries: set[str]) -> float:
    if not teams or not countries:
        return 0.5
    cands = {_norm(c) for c in countries}
    for t in teams:
        tn = _norm(t).replace(" women", "").strip()
        if tn in cands or (_COUNTRY_ALIASES.get(tn, set()) & cands):
            return 1.0
    return 0.0


def score_candidate(p: PlayerRecord, c: WikidataPerson) -> ScoredCandidate:
    names = [n for n in [c.label, *sorted(c.aliases)] if n]
    ns = name_similarity(p.names, names)
    cricketer = 1.0 if c.is_cricketer else 0.0
    gender = 0.5
    if p.gender and c.gender:
        gender = 1.0 if (p.gender == "male") == (c.gender == "male") else 0.0
    country = _country_match(p.international_teams, c.sport_countries | c.citizenships)
    dob = 0.5
    penalty = 0.0
    if c.dob and p.first_match_date:
        age = (p.first_match_date - c.dob).days / 365.25
        dob, penalty = (1.0, 0.0) if 12 <= age <= 55 else (0.0, 0.4)

    score = 0.55 * ns + 0.15 * cricketer + 0.10 * gender + 0.10 * country + 0.10 * dob - penalty
    reason = ""
    if p.cricinfo_ids and c.cricinfo_ids and not (set(p.cricinfo_ids) & c.cricinfo_ids):
        score, reason = 0.0, "different Cricinfo ID"
    elif gender == 0.0:
        reason = "gender mismatch"
    elif penalty:
        reason = "implausible age at first match"
    return ScoredCandidate(c.qid, c.label, round(max(score, 0.0), 4), round(ns, 4),
                           cricketer, gender, country, dob, reason)


def decide(scored: list[ScoredCandidate], *, auto: float, review: float, margin: float
           ) -> tuple[str, ScoredCandidate | None]:
    """-> ('auto' | 'review' | 'reject', best candidate)"""
    if not scored:
        return "reject", None
    ranked = sorted(scored, key=lambda s: s.score, reverse=True)
    best = ranked[0]
    runner_up = ranked[1].score if len(ranked) > 1 else 0.0
    if best.score >= auto and best.score - runner_up >= margin:
        return "auto", best
    if best.score >= review:
        return "review", best
    return "reject", best
