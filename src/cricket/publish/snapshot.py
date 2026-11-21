"""Blue/green serving snapshots: how the dashboard reads while the pipeline writes.

DuckDB allows one read-write process OR many read-only ones, and Windows file locks are strict.
If the dashboard opened the warehouse, the nightly pipeline would fail. So:

  1. build data/serving/cricket_<UTC ts>.duckdb.building from the warehouse's core + marts;
  2. rename it to .duckdb (nobody has it open yet, so the rename always succeeds);
  3. atomically repoint data/serving/CURRENT at it;
  4. delete old snapshots, skipping any a dashboard still has open (retried next publish).

The dashboard reads CURRENT and opens that file read_only=True. Neither side ever blocks the
other, a failed build never touches CURRENT, and rolling back means editing CURRENT.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from cricket.config import Settings
from cricket.db import finish_run, pipeline_lock, start_run, writer_connection

log = logging.getLogger(__name__)

SERVED_SCHEMAS = ("core", "marts")
POINTER = "CURRENT"


class PublishError(RuntimeError):
    pass


# Every consumer of a snapshot (dashboard, NL Q&A) connects with this. Read-only file, no
# file/network access from SQL (read_csv, ATTACH, COPY ... all fail), no extension loading,
# and settings frozen so a query can't turn any of it back on.
READONLY_CONFIG = {
    "enable_external_access": False,
    "autoload_known_extensions": False,
    "autoinstall_known_extensions": False,
    "threads": 4,
    "lock_configuration": True,
}


def connect_readonly(path: Path | str) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(path), read_only=True, config=dict(READONLY_CONFIG))


def current_snapshot(serving_dir: Path) -> Path | None:
    """Path named by CURRENT, or None if nothing has been published yet."""
    ptr = serving_dir / POINTER
    if not ptr.exists():
        return None
    name = ptr.read_text(encoding="utf-8").strip()
    path = serving_dir / name
    return path if name and path.exists() else None


def _replace_with_retry(src: Path, dst: Path, attempts: int = 10) -> None:
    """os.replace can hit a sharing violation on Windows if a reader has `dst` open for a
    split second; retry briefly."""
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(0.2 * (i + 1))


def _build(wh: duckdb.DuckDBPyConnection, target: Path, run_id: str) -> dict[str, int]:
    """Copy core + marts from the open warehouse connection into a NEW file attached as `snap`.

    The warehouse is read through the connection the pipeline already holds, and only the new
    (unshared) file is ATTACHed. Attaching the warehouse instead fails inside `run-all`: dbt's
    in-process connection still holds that file ("Unique file handle conflict")."""
    counts: dict[str, int] = {}
    rels = wh.execute(f"""
        SELECT schema_name, table_name FROM duckdb_tables()
        WHERE database_name = current_database() AND schema_name IN {SERVED_SCHEMAS}
        UNION ALL
        SELECT schema_name, view_name FROM duckdb_views()
        WHERE database_name = current_database() AND schema_name IN {SERVED_SCHEMAS} AND NOT internal
        ORDER BY 1, 2
    """).fetchall()
    if not any(t == "fact_delivery" for _, t in rels):
        raise PublishError("warehouse has no core.fact_delivery. Run `cricket transform` first.")
    wh.execute(f"ATTACH '{target.as_posix()}' AS snap")
    try:
        for schema in (*SERVED_SCHEMAS, "meta"):
            wh.execute(f"CREATE SCHEMA IF NOT EXISTS snap.{schema}")
        for schema, table in rels:
            # Views (e.g. marts.mart_match_context) are materialised: the snapshot is standalone.
            wh.execute(f"CREATE TABLE snap.{schema}.{table} AS SELECT * FROM {schema}.{table}")
            counts[f"{schema}.{table}"] = wh.execute(f"SELECT count(*) FROM snap.{schema}.{table}").fetchone()[0]
        wh.execute("""
            CREATE TABLE snap.meta.snapshot_info AS SELECT
                ?::VARCHAR AS run_id, now() AS built_at,
                (SELECT max(start_date) FROM snap.core.dim_match) AS data_through,
                (SELECT count(*) FROM snap.core.fact_match) AS matches,
                'Match data: Cricsheet (cricsheet.org), Open Data Commons Attribution License (ODC-BY). '
                || 'Player attributes: Wikidata (CC0) and Wikipedia (CC BY-SA).' AS attribution
        """, [run_id])
        wh.execute("CHECKPOINT snap")
    finally:
        wh.execute("DETACH snap")
    return counts


def publish(settings: Settings, run_id: str) -> dict[str, Any]:
    serving = settings.path(settings.paths.serving_dir)
    serving.mkdir(parents=True, exist_ok=True)
    name = f"cricket_{datetime.now(UTC):%Y%m%dT%H%M%SZ}.duckdb"
    building = serving / (name + ".building")
    final = serving / name

    summary: dict[str, Any] = {"run_id": run_id, "snapshot": name}
    with pipeline_lock(settings):  # the warehouse must not change while we copy it
        with writer_connection(settings, acquire_lock=False) as con:
            start_run(con, run_id, "publish")
        ok = False
        try:
            building.unlink(missing_ok=True)
            with writer_connection(settings, acquire_lock=False) as con:
                summary["tables"] = _build(con, building, run_id)
            os.replace(building, final)
            tmp_ptr = serving / (POINTER + ".tmp")
            tmp_ptr.write_text(name, encoding="utf-8")
            _replace_with_retry(tmp_ptr, serving / POINTER)
            summary["size_mb"] = round(final.stat().st_size / 1e6, 1)
            summary["pruned"] = prune(serving, keep=settings.serving_keep)
            ok = True
        finally:
            building.unlink(missing_ok=True)
            with writer_connection(settings, acquire_lock=False) as con:
                finish_run(con, run_id, "success" if ok else "failed", summary)
    log.info("published %s (%.1f MB)", name, summary.get("size_mb", 0))
    return summary


def prune(serving: Path, keep: int) -> list[str]:
    """Delete all but the newest `keep` snapshots. CURRENT's target is never deleted, and files
    still open in a dashboard (PermissionError on Windows) are skipped until next time."""
    current = current_snapshot(serving)
    snaps = sorted(serving.glob("cricket_*.duckdb"), key=lambda p: p.name, reverse=True)
    deleted = []
    for old in snaps[keep:]:
        if current is not None and old.resolve() == current.resolve():
            continue
        try:
            old.unlink()
            Path(str(old) + ".wal").unlink(missing_ok=True)
            deleted.append(old.name)
        except PermissionError:
            log.info("snapshot %s still in use; will retry next publish", old.name)
    return deleted
