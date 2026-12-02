"""Load Cricsheet match JSON from a zip into raw.match_json, incrementally and idempotently.

Per zip member:
  1. Fast skip: (CRC32, size) from the zip directory equals the manifest -> unchanged, no read.
  2. Otherwise read the bytes and hash them (SHA-256); same hash as the manifest -> unchanged.
  3. Cheap scope pre-filter: a regex reads "match_type" from the bytes. Clearly out-of-scope files
     (ODI/Test/...) are recorded in the manifest and never extracted.
  4. Remaining candidates are written to a per-run folder and loaded in batches with DuckDB's
     read_text(). DuckDB validates the JSON and extracts the metadata, and the batch is upserted
     inside one transaction.

Why read_text() rather than read_json()? We want the *original document, losslessly* in RAW.
read_json() infers one schema across thousands of heterogeneous files (optional keys such as
target, powerplays and replacements come and go), which can mis-type fields or reshape them.
read_text() + TRY_CAST(... AS JSON) keeps the full document and still validates it. Staging (dbt,
Phase 2) does the structured parsing with DuckDB's JSON functions.

Storage: Cricsheet files are pretty-printed, and ~55% of the bytes are indentation. With
`ingest.minify_payload` (default true) the payload is stored minified via json(). It is
semantically identical, ~2.3x smaller, and faster to scan. sha256 always hashes the ORIGINAL file
bytes, and the byte-exact original stays in the archived zip.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import shutil
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import duckdb

from cricket.config import Settings
from cricket.db import utcnow

log = logging.getLogger(__name__)

MATCH_FILE_RE = re.compile(r"^[A-Za-z0-9_-]+\.json$")
# Exact key match: does not match "match_type_number".
_MATCH_TYPE_RE = re.compile(rb'"match_type"\s*:\s*"([^"]+)"')
_GENDER_RE = re.compile(rb'"gender"\s*:\s*"([^"]+)"')


@dataclass
class LoadStats:
    zip_path: str
    full_scan: bool
    members_total: int = 0
    skipped_unchanged: int = 0
    prefiltered_out_of_scope: int = 0
    candidates: int = 0
    inserted: int = 0
    updated: int = 0
    out_of_scope: int = 0
    invalid_json: int = 0
    marked_removed: int = 0
    restored: int = 0
    removal_check_skipped: bool = False
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class _Member:
    match_id: str
    sha256: str
    crc32: int
    size: int
    file_name: str


def _sniff(data: bytes, rx: re.Pattern[bytes]) -> str | None:
    m = rx.search(data[:8192]) or rx.search(data)  # "info" is near the top in Cricsheet files
    return m.group(1).decode("utf-8", "replace") if m else None


def _manifest_index(con: duckdb.DuckDBPyConnection) -> dict[str, tuple[str, int, int]]:
    rows = con.execute(
        "SELECT match_id, sha256, member_crc32, member_size FROM raw.ingest_manifest"
    ).fetchall()
    return {r[0]: (r[1], r[2], r[3]) for r in rows}


def _upsert_manifest(
    con: duckdb.DuckDBPyConnection,
    rows: list[tuple[str, str, int, int, str | None, str | None, str]],
    source_zip: str,
    ts: Any,
) -> None:
    """rows: (match_id, sha256, crc32, size, match_type, gender, status)"""
    if not rows:
        return
    cols = list(zip(*rows, strict=True))
    con.execute(
        """
        INSERT INTO raw.ingest_manifest
            (match_id, sha256, member_crc32, member_size, match_type, gender, status,
             source_zip, first_seen_at, last_changed_at)
        SELECT unnest($ids), unnest($shas), unnest($crcs), unnest($sizes),
               unnest($types), unnest($genders), unnest($statuses), $zip, $ts, $ts
        ON CONFLICT (match_id) DO UPDATE SET
            sha256 = EXCLUDED.sha256,
            member_crc32 = EXCLUDED.member_crc32,
            member_size = EXCLUDED.member_size,
            match_type = EXCLUDED.match_type,
            gender = EXCLUDED.gender,
            status = EXCLUDED.status,
            source_zip = EXCLUDED.source_zip,
            last_changed_at = EXCLUDED.last_changed_at
        """,
        {
            "ids": list(cols[0]),
            "shas": list(cols[1]),
            "crcs": list(cols[2]),
            "sizes": list(cols[3]),
            "types": list(cols[4]),
            "genders": list(cols[5]),
            "statuses": list(cols[6]),
            "zip": source_zip,
            "ts": ts,
        },
    )


def _load_batch(
    con: duckdb.DuckDBPyConnection,
    batch: list[_Member],
    files: list[str],
    *,
    source_zip: str,
    match_types: list[str],
    minify: bool,
    run_id: str,
    stats: LoadStats,
) -> None:
    ts = utcnow()
    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(
            """
            CREATE OR REPLACE TEMP TABLE _cand AS
            SELECT unnest($ids) AS match_id, unnest($shas) AS sha256, unnest($crcs) AS crc32,
                   unnest($sizes) AS size, unnest($names) AS file_name
            """,
            {
                "ids": [m.match_id for m in batch],
                "shas": [m.sha256 for m in batch],
                "crcs": [m.crc32 for m in batch],
                "sizes": [m.size for m in batch],
                "names": [m.file_name for m in batch],
            },
        )
        # Regex takes the basename without .json; works for / and \ separators.
        con.execute(
            r"""
            CREATE OR REPLACE TEMP TABLE _parsed AS
            WITH t AS (
                SELECT regexp_extract(filename, '([^/\\]+)\.json$', 1) AS match_id,
                       CASE WHEN $minify THEN json(TRY_CAST(content AS JSON))
                            ELSE TRY_CAST(content AS JSON) END     AS payload
                FROM read_text($files)
            )
            SELECT c.*,
                   t.payload,
                   json_extract_string(t.payload, '$.info.match_type')                AS match_type,
                   json_extract_string(t.payload, '$.info.gender')                    AS gender,
                   TRY_CAST(json_extract_string(t.payload, '$.info.dates[0]') AS DATE) AS match_start_date,
                   json_extract_string(t.payload, '$.meta.data_version')              AS data_version,
                   TRY_CAST(json_extract_string(t.payload, '$.meta.revision') AS INTEGER) AS revision,
                   CASE
                       WHEN t.payload IS NULL THEN 'invalid_json'
                       WHEN list_contains($types, json_extract_string(t.payload, '$.info.match_type'))
                           THEN 'included'
                       ELSE 'out_of_scope'
                   END AS status,
                   m.sha256 AS existing_sha256
            FROM _cand c
            JOIN t USING (match_id)
            LEFT JOIN raw.match_json m USING (match_id)
            """,
            {"files": files, "types": match_types, "minify": minify},
        )

        counts = dict(
            con.execute(
                """
                SELECT CASE WHEN status <> 'included' THEN status
                            WHEN existing_sha256 IS NULL THEN 'inserted'
                            WHEN existing_sha256 <> sha256 THEN 'updated'
                            ELSE 'same' END AS k,
                       count(*)
                FROM _parsed GROUP BY 1
                """
            ).fetchall()
        )
        missing = len(batch) - sum(counts.values())
        if missing:
            raise RuntimeError(f"{missing} extracted files were not read back by read_text()")

        # 1. Archive the versions being replaced.
        con.execute(
            """
            INSERT INTO raw.match_json_history
                (match_id, sha256, payload, revision, source_zip,
                 superseded_at, superseded_by_sha256, superseded_by_run_id)
            SELECT m.match_id, m.sha256, m.payload, m.revision, m.source_zip, $ts, p.sha256, $run
            FROM raw.match_json m
            JOIN _parsed p USING (match_id)
            WHERE p.status = 'included' AND m.sha256 <> p.sha256
            """,
            {"ts": ts, "run": run_id},
        )
        # 2. Upsert new/changed in-scope matches (identical hashes are excluded, so re-runs
        #    never bump load_count).
        con.execute(
            """
            INSERT INTO raw.match_json
                (match_id, file_name, source_zip, sha256, payload, match_type, gender,
                 match_start_date, data_version, revision, first_loaded_at, updated_at,
                 load_run_id, load_count, removed_from_source_at)
            SELECT match_id, file_name, $zip, sha256, payload, match_type, gender,
                   match_start_date, data_version, revision, $ts, $ts, $run, 1, NULL
            FROM _parsed
            WHERE status = 'included'
              AND (existing_sha256 IS NULL OR existing_sha256 <> sha256)
            ON CONFLICT (match_id) DO UPDATE SET
                file_name = EXCLUDED.file_name,
                source_zip = EXCLUDED.source_zip,
                sha256 = EXCLUDED.sha256,
                payload = EXCLUDED.payload,
                match_type = EXCLUDED.match_type,
                gender = EXCLUDED.gender,
                match_start_date = EXCLUDED.match_start_date,
                data_version = EXCLUDED.data_version,
                revision = EXCLUDED.revision,
                updated_at = EXCLUDED.updated_at,
                load_run_id = EXCLUDED.load_run_id,
                load_count = load_count + 1,
                removed_from_source_at = NULL
            """,
            {"zip": source_zip, "ts": ts, "run": run_id},
        )
        # 3. Record every candidate in the manifest (any status).
        rows = con.execute(
            "SELECT match_id, sha256, crc32, size, match_type, gender, status FROM _parsed"
        ).fetchall()
        _upsert_manifest(con, rows, source_zip, ts)
        con.execute("DROP TABLE IF EXISTS _cand")
        con.execute("DROP TABLE IF EXISTS _parsed")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

    stats.inserted += counts.get("inserted", 0)
    stats.updated += counts.get("updated", 0)
    stats.out_of_scope += counts.get("out_of_scope", 0)
    stats.invalid_json += counts.get("invalid_json", 0)
    if counts.get("invalid_json"):
        log.warning("%d invalid JSON file(s) in batch; recorded in raw.ingest_manifest",
                    counts["invalid_json"])


def _mark_removed(
    con: duckdb.DuckDBPyConnection, seen_ids: list[str], settings: Settings, stats: LoadStats
) -> None:
    """After a FULL scan: flag in-scope matches that Cricsheet no longer publishes."""
    active = con.execute(
        "SELECT count(*) FROM raw.match_json WHERE removed_from_source_at IS NULL"
    ).fetchone()[0]
    if active == 0:
        return
    con.execute("CREATE OR REPLACE TEMP TABLE _seen AS SELECT unnest($ids) AS match_id",
                {"ids": seen_ids})
    still_present = con.execute(
        """SELECT count(*) FROM raw.match_json m SEMI JOIN _seen s USING (match_id)
           WHERE m.removed_from_source_at IS NULL"""
    ).fetchone()[0]
    ratio = still_present / active
    if ratio < settings.ingest.min_full_scan_ratio:
        msg = (f"full zip contains only {ratio:.1%} of known matches; "
               "skipping removal flags (truncated or wrong zip?)")
        log.warning(msg)
        stats.removal_check_skipped = True
        stats.warnings.append(msg)
        return
    ts = utcnow()
    stats.marked_removed = con.execute(
        """UPDATE raw.match_json SET removed_from_source_at = $ts
           WHERE removed_from_source_at IS NULL
             AND match_id NOT IN (SELECT match_id FROM _seen)""",
        {"ts": ts},
    ).fetchone()[0]
    stats.restored = con.execute(
        """UPDATE raw.match_json SET removed_from_source_at = NULL, updated_at = $ts
           WHERE removed_from_source_at IS NOT NULL
             AND match_id IN (SELECT match_id FROM _seen)""",
        {"ts": ts},  # bump updated_at so incremental dbt builds pick the match up again
    ).fetchone()[0]
    con.execute("DROP TABLE IF EXISTS _seen")
    if stats.marked_removed:
        log.warning("%d match(es) no longer in Cricsheet full zip; flagged removed_from_source_at",
                    stats.marked_removed)


def load_zip(
    con: duckdb.DuckDBPyConnection,
    zip_path: Path,
    *,
    settings: Settings,
    run_id: str,
    full_scan: bool,
    rescan: bool = False,
) -> LoadStats:
    """Load one Cricsheet zip. `full_scan=True` only for the complete archive (enables removal
    flags). `rescan=True` ignores the manifest (use after widening `match_types`)."""
    stats = LoadStats(zip_path=str(zip_path), full_scan=full_scan)
    match_types = list(settings.cricsheet.match_types)
    known = {} if rescan else _manifest_index(con)
    source_zip = zip_path.name

    work_dir = settings.path(settings.paths.extract_dir) / run_id / zip_path.stem
    work_dir.mkdir(parents=True, exist_ok=True)

    seen_ids: list[str] = []
    candidates: list[_Member] = []
    prefiltered: list[tuple[str, str, int, int, str | None, str | None, str]] = []

    try:
        with zipfile.ZipFile(zip_path) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                base = PurePosixPath(info.filename).name  # never trust member paths (zip-slip)
                if not base.lower().endswith(".json"):
                    continue  # README.txt etc.
                if not MATCH_FILE_RE.match(base):
                    stats.warnings.append(f"skipped unexpected member name {info.filename!r}")
                    continue
                stats.members_total += 1
                match_id = base[:-5]
                seen_ids.append(match_id)

                prev = known.get(match_id)
                if prev and prev[1] == info.CRC & 0xFFFFFFFF and prev[2] == info.file_size:
                    stats.skipped_unchanged += 1
                    continue

                data = zf.read(info)
                sha = hashlib.sha256(data).hexdigest()
                if prev and prev[0] == sha:
                    stats.skipped_unchanged += 1
                    continue

                mtype = _sniff(data, _MATCH_TYPE_RE)
                if mtype is not None and mtype not in match_types:
                    prefiltered.append((match_id, sha, info.CRC, info.file_size, mtype,
                                        _sniff(data, _GENDER_RE), "out_of_scope"))
                    continue

                (work_dir / base).write_bytes(data)
                candidates.append(_Member(match_id, sha, info.CRC, info.file_size, info.filename))

        stats.prefiltered_out_of_scope = len(prefiltered)
        stats.candidates = len(candidates)
        log.info(
            "%s: %d members, %d unchanged, %d out-of-scope (prefilter), %d to load",
            zip_path.name, stats.members_total, stats.skipped_unchanged,
            len(prefiltered), len(candidates),
        )

        con.execute("BEGIN TRANSACTION")
        try:
            _upsert_manifest(con, prefiltered, source_zip, utcnow())
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise

        size = settings.ingest.batch_size
        for i in range(0, len(candidates), size):
            batch = candidates[i : i + size]
            files = [(work_dir / f"{m.match_id}.json").as_posix() for m in batch]
            _load_batch(con, batch, files, source_zip=source_zip, match_types=match_types,
                        minify=settings.ingest.minify_payload,
                        run_id=run_id, stats=stats)
            log.info("loaded batch %d-%d of %d", i + 1, i + len(batch), len(candidates))

        if full_scan:
            _mark_removed(con, seen_ids, settings, stats)
    finally:
        if not settings.ingest.keep_extracted:
            shutil.rmtree(work_dir, ignore_errors=True)
            # remove the run folder too if now empty
            with contextlib.suppress(OSError):
                work_dir.parent.rmdir()

    log.info("load summary %s", stats.as_dict())
    return stats
