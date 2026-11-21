"""Data-quality gate, run after `transform` and before `publish`.

dbt tests guard each model's *internal* correctness. This gate adds the checks dbt can't
express well: run-over-run comparisons, freshness, cross-layer counts, and a summary of the
dbt run itself. Any ERROR blocks publishing, so the dashboard keeps the last good snapshot.

  error : volume drops, raw vs core match-count gaps, duplicate or NULL keys, runs
          reconciliation, registry gaps, failed dbt tests
  warn  : stale data / ingest, upstream target mismatches, unseen Cricsheet data_version,
          low enrichment coverage
Results are appended to ops.dq_results (history powers the volume-drop check).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

import duckdb

from cricket.config import PROJECT_ROOT, Settings
from cricket.db import finish_run, start_run, utcnow, writer_connection

log = logging.getLogger(__name__)

KNOWN_DATA_VERSIONS = {"1.0.0", "1.1.0", "1.2.0", "1.3.0"}
VOLUME_TABLES = ("core.fact_match", "core.fact_innings", "core.fact_delivery", "core.dim_player")


@dataclass
class CheckResult:
    check_name: str
    severity: str           # error | warn | info
    passed: bool
    observed: float | None = None
    threshold: float | None = None
    detail: str = ""


def _one(con: duckdb.DuckDBPyConnection, sql: str, params: list | None = None) -> Any:
    return con.execute(sql, params or []).fetchone()[0]


# --- individual checks ------------------------------------------------------------------------

def check_core_exists(con, s) -> list[CheckResult]:
    n = _one(con, "SELECT count(*) FROM duckdb_tables() WHERE schema_name='core' AND table_name='fact_delivery'")
    return [CheckResult("core_built", "error", n == 1, n, 1, "run `cricket transform` first" if n != 1 else "")]


def check_volume(con, s) -> list[CheckResult]:
    out = []
    for t in VOLUME_TABLES:
        n = _one(con, f"SELECT count(*) FROM {t}")
        prev = con.execute(
            "SELECT observed FROM ops.dq_results WHERE check_name = ? AND passed "
            "ORDER BY checked_at DESC LIMIT 1", [f"row_count:{t}"]).fetchone()
        ok = n > 0
        detail = ""
        if prev and prev[0]:
            drop = 100.0 * (prev[0] - n) / prev[0]
            ok = ok and drop <= s.dq.max_row_drop_pct
            detail = f"previous {int(prev[0]):,}, change {-drop:+.2f}%"
        out.append(CheckResult(f"row_count:{t}", "error", ok, n, s.dq.max_row_drop_pct, detail))
    return out


def check_raw_vs_core(con, s) -> list[CheckResult]:
    raw = _one(con, "SELECT count(*) FROM raw.match_json WHERE removed_from_source_at IS NULL")
    core = _one(con, "SELECT count(*) FROM core.fact_match")
    return [CheckResult("matches_raw_vs_core", "error", raw == core, core, raw,
                        f"raw {raw:,} vs core {core:,} (run transform after ingest?)" if raw != core else "")]


def check_keys(con, s) -> list[CheckResult]:
    out = []
    for table, key in (("core.fact_delivery", "delivery_key"), ("core.fact_match", "match_key"),
                       ("core.dim_player", "player_key"), ("core.dim_team", "team_key")):
        dupes = _one(con, f"SELECT count(*) - count(DISTINCT {key}) FROM {table}")
        nulls = _one(con, f"SELECT count(*) FILTER (WHERE {key} IS NULL) FROM {table}")
        out.append(CheckResult(f"unique_not_null:{table}.{key}", "error", dupes == 0 and nulls == 0,
                               dupes + nulls, 0, f"{dupes} duplicates, {nulls} nulls" if dupes or nulls else ""))
    return out


def check_runs_reconciliation(con, s) -> list[CheckResult]:
    bad_innings = _one(con, """
        SELECT count(*) FROM core.fact_innings fi
        LEFT JOIN (SELECT match_key, innings_no, sum(runs_total) AS r FROM core.fact_delivery GROUP BY ALL) d
          USING (match_key, innings_no)
        WHERE fi.runs <> coalesce(d.r, 0) + fi.penalty_runs_pre + fi.penalty_runs_post""")
    bad_balls = _one(con, """
        SELECT count(*) FROM core.fact_delivery
        WHERE runs_total <> runs_batter + runs_extras
           OR runs_extras <> extras_wides + extras_noballs + extras_byes + extras_legbyes + extras_penalty""")
    target = _one(con, """
        SELECT count(*) FROM core.fact_match fm JOIN core.dim_match dm USING (match_key)
        WHERE fm.n_regulation_innings = 2 AND fm.target_runs IS NOT NULL AND NOT fm.is_dls
          AND fm.target_overs = dm.scheduled_overs AND fm.target_runs <> fm.inn1_runs + 1""")
    return [
        CheckResult("runs:innings_equal_sum_of_deliveries", "error", bad_innings == 0, bad_innings, 0),
        CheckResult("runs:delivery_components_add_up", "error", bad_balls == 0, bad_balls, 0),
        CheckResult("runs:target_equals_first_innings_plus_one", "error",
                    target <= s.dq.max_target_mismatches, target, s.dq.max_target_mismatches,
                    "a few are upstream Cricsheet discrepancies; many would be a modelling bug"),
    ]


def check_registry(con, s) -> list[CheckResult]:
    gaps = _one(con, """SELECT count(*) FROM core.fact_delivery
                        WHERE batter_key IS NULL OR bowler_key IS NULL OR non_striker_key IS NULL""")
    return [CheckResult("players_have_registry_ids", "error", gaps <= s.dq.max_registry_gaps, gaps,
                        s.dq.max_registry_gaps)]


def check_freshness(con, s) -> list[CheckResult]:
    newest = _one(con, "SELECT max(start_date) FROM core.dim_match")
    age = (utcnow().date() - newest).days if newest else None
    last_ingest = _one(con, """SELECT max(finished_at) FROM ops.pipeline_run
                               WHERE command = 'ingest' AND status = 'success'""")
    ingest_age = (utcnow() - last_ingest).total_seconds() / 86400 if last_ingest else None
    return [
        CheckResult("freshness:newest_match_age_days", "warn",
                    age is not None and age <= s.dq.max_data_age_days, age, s.dq.max_data_age_days,
                    f"newest match {newest}"),
        CheckResult("freshness:last_ingest_age_days", "warn",
                    ingest_age is not None and ingest_age <= s.dq.max_ingest_age_days,
                    None if ingest_age is None else round(ingest_age, 2), s.dq.max_ingest_age_days),
    ]


def check_schema_drift(con, s) -> list[CheckResult]:
    versions = {r[0] for r in con.execute("SELECT DISTINCT data_version FROM raw.match_json").fetchall()}
    unseen = sorted(v for v in versions - KNOWN_DATA_VERSIONS if v)
    return [CheckResult("cricsheet_data_version_known", "warn", not unseen, len(unseen), 0,
                        f"new Cricsheet format version(s) {unseen}: review staging models" if unseen else "")]


def check_enrichment(con, s) -> list[CheckResult]:
    total, ided = con.execute(
        "SELECT count(*), count(wikidata_qid) FROM core.dim_player").fetchone()
    pct = 100.0 * ided / total if total else 0.0
    return [CheckResult("enrichment_coverage_pct", "info", True, round(pct, 1), None,
                        "run `cricket enrich` (needs Wikimedia contact in .env)" if ided == 0 else "")]


def check_dbt_results(con, s) -> list[CheckResult]:
    path = PROJECT_ROOT / "dbt" / "target" / "run_results.json"
    if not path.exists():
        return [CheckResult("dbt_tests", "warn", False, None, None, "no dbt run_results.json found")]
    results = json.loads(path.read_text(encoding="utf-8")).get("results", [])
    failed = [r["unique_id"] for r in results if r.get("status") in ("fail", "error")]
    warned = [r["unique_id"] for r in results if r.get("status") == "warn"]
    return [
        CheckResult("dbt_tests_failed", "error", not failed, len(failed), 0, ", ".join(failed[:5])),
        CheckResult("dbt_tests_warned", "info", True, len(warned), None,
                    ", ".join(w.split(".")[-1] for w in warned[:5])),
    ]


CHECKS: list[Callable[[duckdb.DuckDBPyConnection, Settings], list[CheckResult]]] = [
    check_volume, check_raw_vs_core, check_keys, check_runs_reconciliation, check_registry,
    check_freshness, check_schema_drift, check_enrichment, check_dbt_results,
]


def run_dq(settings: Settings, run_id: str) -> dict[str, Any]:
    """Run every check; record results; return a summary with `ok` (no failed ERROR checks)."""
    results: list[CheckResult] = []
    with writer_connection(settings) as con:
        start_run(con, run_id, "dq")
        results += check_core_exists(con, settings)
        if results[0].passed:
            for check in CHECKS:
                try:
                    results += check(con, settings)
                except duckdb.Error as exc:  # a broken check is itself an error, never a silent pass
                    results.append(CheckResult(check.__name__, "error", False, None, None, repr(exc)))
        ts = utcnow()
        con.executemany(
            "INSERT INTO ops.dq_results VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [[run_id, r.check_name, r.severity, r.passed, r.observed, r.threshold, r.detail, ts]
             for r in results])
        errors = [r for r in results if r.severity == "error" and not r.passed]
        warns = [r for r in results if r.severity == "warn" and not r.passed]
        summary = {
            "run_id": run_id, "ok": not errors,
            "errors": [asdict(r) for r in errors], "warnings": [asdict(r) for r in warns],
            "checks": len(results),
        }
        finish_run(con, run_id, "success" if not errors else "failed", summary)
    for r in results:
        level = logging.INFO if r.passed else (logging.ERROR if r.severity == "error" else logging.WARNING)
        log.log(level, "dq %-48s %-5s %s observed=%s threshold=%s %s", r.check_name, r.severity,
                "PASS" if r.passed else "FAIL", r.observed, r.threshold, r.detail)
    return summary
