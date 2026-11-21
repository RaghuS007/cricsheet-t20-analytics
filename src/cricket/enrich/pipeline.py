"""`cricket enrich`: give each dim_player a Wikidata identity, then pull attributes.

Order of preference (legitimate structured sources first, HTML scraping never):
  1. manual decisions from the review queue
  2. exact ID join: Cricsheet people.csv key_cricinfo* == Wikidata P2697   (confidence 1.0)
  3. exact ID join: key_cricketarchive* == Wikidata P2698                   (confidence 0.98)
  4. fuzzy: search cricketers by surname, score, then auto-accept / review / reject
Then: Wikidata facts for every identified item, Wikipedia infobox for items with an article.

Needs core.dim_player, so run `cricket transform` first. Run transform again afterwards to
push the attributes into dim_player.
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from typing import Any

import duckdb

from cricket.config import Settings
from cricket.db import finish_run, pipeline_lock, start_run, utcnow, writer_connection
from cricket.enrich import matcher, wikidata, wikipedia
from cricket.enrich.http import PoliteHttp
from cricket.enrich.matcher import PlayerRecord
from cricket.enrich.review_queue import ReviewQueue

log = logging.getLogger(__name__)


class EnrichError(RuntimeError):
    pass


def load_players(con: duckdb.DuckDBPyConnection) -> list[PlayerRecord]:
    exists = con.execute(
        "SELECT count(*) FROM information_schema.tables WHERE table_schema='core' AND table_name='dim_player'"
    ).fetchone()[0]
    if not exists:
        raise EnrichError("core.dim_player not found. Run `cricket transform` first.")
    cols = [r[0] for r in con.execute("DESCRIBE core.dim_player").fetchall()]
    ci = [c for c in cols if re.fullmatch(r"key_cricinfo(_\d+)?", c)]
    ca = [c for c in cols if re.fullmatch(r"key_cricketarchive(_\d+)?", c)]
    rows = con.execute(f"""
        WITH intl AS (
            SELECT b.player_key, list(DISTINCT t.team_name) AS teams
            FROM core.bridge_match_player b JOIN core.dim_team t USING (team_key)
            WHERE t.team_type = 'international'
            GROUP BY 1
        )
        SELECT p.player_key, p.player_name, p.unique_name, coalesce(p.alt_names, []), p.gender,
               [{', '.join('p.' + c for c in ci) or 'NULL'}],
               [{', '.join('p.' + c for c in ca) or 'NULL'}],
               p.first_match_date, p.n_matches, coalesce(i.teams, [])
        FROM core.dim_player p LEFT JOIN intl i USING (player_key)
        ORDER BY p.n_matches DESC, p.player_key
    """).fetchall()
    return [
        PlayerRecord(r[0], r[1], r[2], tuple(r[3]), r[4],
                     tuple(x.strip() for x in r[5] if x), tuple(x.strip() for x in r[6] if x),
                     r[7], int(r[8]), tuple(r[9]))
        for r in rows
    ]


def _insert(con: duckdb.DuckDBPyConnection, table: str, rows: list[dict[str, Any]],
            json_cols: tuple[str, ...] = ()) -> None:
    """Bulk insert via list parameters + unnest (much faster than executemany in DuckDB)."""
    if not rows:
        return
    cols = list(rows[0])
    select = ", ".join(
        f"unnest(${c})::JSON" if c in json_cols else f"unnest(${c})" for c in cols)
    con.execute(f"INSERT INTO {table} ({', '.join(cols)}) SELECT {select}",
                {c: [r[c] for r in rows] for c in cols})


def _person_row(p: wikidata.WikidataPerson, ts) -> dict[str, Any]:
    b = p.bowling
    role, detail = p.role
    return {
        "wikidata_qid": p.qid, "label": p.label, "dob": p.dob, "dob_precision": p.dob_precision,
        "dob_conflict": p.dob_conflict, "gender": p.gender,
        "citizenships": sorted(p.citizenships), "sport_countries": sorted(p.sport_countries),
        "bowling_styles_raw": sorted(p.bowling_styles), "playing_hands_raw": sorted(p.playing_hands),
        "positions_raw": sorted(p.positions), "cricinfo_ids": sorted(p.cricinfo_ids),
        "is_cricketer": p.is_cricketer, "enwiki_title": p.enwiki_title,
        "batting_hand": p.batting_hand, "bowling_arm": b.arm, "bowling_type": b.type,
        "bowling_style": b.style, "playing_role": role, "playing_role_detail": detail,
        "retrieved_at": ts,
    }


def _infobox_row(ib: wikipedia.Infobox, ts) -> dict[str, Any]:
    return {
        "enwiki_title": ib.title, "revid": ib.revid, "source_url": ib.source_url,
        "batting_raw": ib.batting_raw, "bowling_raw": ib.bowling_raw, "role_raw": ib.role_raw,
        "country_raw": ib.country_raw, "birth_date": ib.birth_date,
        "batting_hand": ib.batting_hand, "bowling_arm": ib.bowling_arm,
        "bowling_type": ib.bowling_type, "bowling_style": ib.bowling_style,
        "playing_role": ib.playing_role, "playing_role_detail": ib.playing_role_detail,
        "retrieved_at": ts,
    }


def run_enrich(
    settings: Settings,
    run_id: str,
    *,
    limit: int | None = None,
    skip_fuzzy: bool = False,
    skip_wikipedia: bool = False,
    http: PoliteHttp | None = None,
) -> dict[str, Any]:
    cfg = settings.enrich
    queue = ReviewQueue(settings.path(cfg.review_db))
    own_http = http is None
    http = http or PoliteHttp(settings)
    summary: dict[str, Any] = {"run_id": run_id}

    with pipeline_lock(settings):
        with writer_connection(settings, acquire_lock=False) as con:
            start_run(con, run_id, "enrich")
            players = load_players(con)
        if limit:
            players = players[:limit]  # already ordered by n_matches desc
        summary["players"] = len(players)
        ok = False
        try:
            decisions = queue.decisions()
            approved: dict[str, str] = {pk: q for (pk, q), st in decisions.items() if st == "approved"}
            rejected: dict[str, set[str]] = defaultdict(set)
            for (pk, q), st in decisions.items():
                if st == "rejected":
                    rejected[pk].add(q)

            # 1-3: manual + exact ID joins -------------------------------------------------------
            ci_map, ca_map = wikidata.fetch_id_map(http, cfg.wikidata_sparql_url)
            identity: dict[str, dict[str, Any]] = {}
            for p in players:
                if p.player_key in approved:
                    identity[p.player_key] = {"qid": approved[p.player_key], "method": "manual",
                                              "confidence": 1.0, "evidence": {}}
                    continue
                for ids, idmap, method, conf in ((p.cricinfo_ids, ci_map, "cricinfo_id", 1.0),
                                                 (p.cricketarchive_ids, ca_map, "cricketarchive_id", 0.98)):
                    cands = set().union(*(idmap.get(i, set()) for i in ids)) - rejected[p.player_key]
                    if cands:
                        # Duplicate Wikidata items: keep the oldest (lowest Q-number), note the rest.
                        best = min(cands, key=lambda q: int(q[1:]))
                        identity[p.player_key] = {
                            "qid": best, "method": method,
                            "confidence": conf if len(cands) == 1 else conf - 0.05,
                            "evidence": {"ids": list(ids), "alternatives": sorted(cands - {best})},
                        }
                        break

            # 4: fuzzy for the rest (bounded) -------------------------------------------------
            candidate_rows: list[dict[str, Any]] = []
            if not skip_fuzzy:
                eligible = [p for p in players if p.player_key not in identity
                            and p.n_matches >= cfg.fuzzy_min_matches][: cfg.fuzzy_max_players]
                log.info("fuzzy matching %d unidentified players", len(eligible))
                search: dict[str, list[str]] = {}
                for p in eligible:
                    qids = wikidata.search_cricketers(http, cfg.wikidata_api_url, p.surname,
                                                      maxlag=cfg.maxlag_s)
                    search[p.player_key] = [q for q in qids if q not in rejected[p.player_key]]
                people = wikidata.fetch_people(
                    http, cfg.wikidata_sparql_url, [q for qs in search.values() for q in qs],
                    batch_size=cfg.sparql_batch_size)
                taken = {v["qid"] for v in identity.values()}
                ts = utcnow()
                for p in eligible:
                    scored = [matcher.score_candidate(p, people[q]) for q in search[p.player_key] if q in people]
                    # an item already tied to another player by ID can't be this player
                    scored = [s for s in scored if s.qid not in taken]
                    decision, best = matcher.decide(scored, auto=cfg.auto_accept_threshold,
                                                    review=cfg.review_threshold, margin=cfg.min_margin)
                    for s in scored:
                        candidate_rows.append({
                            "player_key": p.player_key, "wikidata_qid": s.qid, "candidate_label": s.label,
                            "score": s.score,
                            "decision": decision if best and s.qid == best.qid else "reject",
                            "evidence": json.dumps(s.evidence()), "run_id": run_id, "created_at": ts})
                    if decision == "auto" and best:
                        identity[p.player_key] = {"qid": best.qid, "method": "fuzzy_auto",
                                                  "confidence": best.score, "evidence": best.evidence()}
                        taken.add(best.qid)
                    elif decision == "review":
                        for s in sorted(scored, key=lambda s: s.score, reverse=True)[:3]:
                            if s.score >= cfg.review_threshold:
                                queue.add_pending(p.player_key, s.qid, player_name=p.player_name,
                                                  label=s.label, score=s.score, evidence=s.evidence())

            # details + infoboxes ----------------------------------------------------------
            people = wikidata.fetch_people(http, cfg.wikidata_sparql_url,
                                           [v["qid"] for v in identity.values()],
                                           batch_size=cfg.sparql_batch_size)
            infoboxes: dict[str, wikipedia.Infobox | None] = {}
            if not skip_wikipedia:
                titles = [p.enwiki_title for p in people.values() if p.enwiki_title]
                infoboxes = wikipedia.fetch_infoboxes(http, cfg.wikipedia_api_url, titles,
                                                      batch_size=cfg.wikipedia_batch_size,
                                                      maxlag=cfg.maxlag_s)

            ts = utcnow()
            id_rows = [{"player_key": pk, "wikidata_qid": v["qid"], "match_method": v["method"],
                        "confidence": float(v["confidence"]),
                        "evidence": json.dumps(v["evidence"], default=str),
                        "matched_at": ts, "run_id": run_id} for pk, v in identity.items()]
            person_rows = [_person_row(p, ts) for p in people.values()]
            box_rows = list({ib.title: _infobox_row(ib, ts) for ib in infoboxes.values() if ib}.values())

            with writer_connection(settings, acquire_lock=False) as con:
                con.execute("BEGIN TRANSACTION")
                try:
                    for t in ("player_identity", "wikidata_person", "wikipedia_infobox", "match_candidates"):
                        con.execute(f"DELETE FROM enrich.{t}")
                    _insert(con, "enrich.player_identity", id_rows, json_cols=("evidence",))
                    _insert(con, "enrich.wikidata_person", person_rows)
                    _insert(con, "enrich.wikipedia_infobox", box_rows)
                    _insert(con, "enrich.match_candidates", candidate_rows, json_cols=("evidence",))
                    con.execute("COMMIT")
                except Exception:
                    con.execute("ROLLBACK")
                    raise

            summary.update({
                "identified": len(identity),
                "by_method": dict(Counter(v["method"] for v in identity.values())),
                "unidentified": len(players) - len(identity),
                "wikidata_people": len(person_rows),
                "infoboxes_parsed": len(box_rows),
                "fuzzy_candidates_scored": len(candidate_rows),
                "review_queue": queue.counts(),
                "http": dict(http.stats),
            })
            ok = True
        finally:
            with writer_connection(settings, acquire_lock=False) as con:
                finish_run(con, run_id, "success" if ok else "failed", summary)
            if own_http:
                http.close()
    log.info("enrich summary %s", summary)
    return summary
