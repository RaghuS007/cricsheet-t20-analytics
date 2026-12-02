"""DuckDB connection management and the single-writer guard.

Only the pipeline opens the warehouse read-write, always through `writer_connection()`. A file
lock serialises pipeline runs (Task Scheduler + a manual run never collide), and a clear error is
raised if some *other* process (DBeaver, a notebook) holds DuckDB's own lock.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib import resources
from typing import Any

import duckdb
from filelock import FileLock, Timeout

from cricket.config import Settings

log = logging.getLogger(__name__)


class PipelineLockedError(RuntimeError):
    """Another pipeline run holds the writer lock."""


class WarehouseBusyError(RuntimeError):
    """A non-pipeline process has the DuckDB file open."""


def utcnow() -> datetime:
    """Naive UTC timestamp for TIMESTAMP columns."""
    return datetime.now(UTC).replace(tzinfo=None)


def apply_raw_ddl(con: duckdb.DuckDBPyConnection) -> None:
    for pkg, name in (("cricket.ingest", "sql/raw_ddl.sql"), ("cricket.enrich", "sql/enrich_ddl.sql"),
                      ("cricket.ingest", "sql/mssql_ddl.sql")):
        con.execute(resources.files(pkg).joinpath(name).read_text(encoding="utf-8"))


_LOCKS: dict[str, FileLock] = {}


@contextmanager
def pipeline_lock(settings: Settings) -> Iterator[None]:
    """Cross-process lock serialising pipeline steps. Hold it around anything that writes the
    warehouse, including dbt (which opens its own DuckDB connection).

    Re-entrant within one process (one FileLock object per path; FileLock counts nested
    acquires), so `run-all` can hold it across every step while each step also takes it.
    A *different* process still waits/fails, which is the point."""
    wh = settings.path(settings.paths.warehouse)
    wh.parent.mkdir(parents=True, exist_ok=True)
    path = str(wh) + ".pipeline.lock"
    lock = _LOCKS.setdefault(path, FileLock(path))
    lock.timeout = settings.duckdb.lock_timeout_s
    try:
        lock.acquire()
    except Timeout as exc:
        raise PipelineLockedError(
            f"Another pipeline run holds {lock.lock_file} (waited {settings.duckdb.lock_timeout_s}s)."
        ) from exc
    try:
        yield
    finally:
        lock.release()


@contextmanager
def writer_connection(
    settings: Settings, *, acquire_lock: bool = True
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Read-write connection. Pass acquire_lock=False only when the caller already holds
    `pipeline_lock` (a second FileLock on the same file would wait for itself)."""
    if acquire_lock:
        with pipeline_lock(settings), writer_connection(settings, acquire_lock=False) as con:
            yield con
        return

    wh = settings.path(settings.paths.warehouse)
    wh.parent.mkdir(parents=True, exist_ok=True)
    con: duckdb.DuckDBPyConnection | None = None
    try:
        try:
            con = duckdb.connect(str(wh))
        except duckdb.IOException as exc:
            raise WarehouseBusyError(
                f"Cannot open {wh} for writing: another process has it open "
                "(close DBeaver/notebooks; the dashboard must use serving snapshots)."
            ) from exc
        con.execute(f"SET memory_limit = '{settings.duckdb.memory_limit}'")
        con.execute(f"SET threads = {int(settings.duckdb.threads)}")
        con.execute("SET preserve_insertion_order = false")  # lower memory on big inserts
        apply_raw_ddl(con)
        yield con
    finally:
        if con is not None:
            con.close()


# --- ops.pipeline_run helpers ---------------------------------------------------------------


def start_run(con: duckdb.DuckDBPyConnection, run_id: str, command: str) -> None:
    con.execute(
        "INSERT INTO ops.pipeline_run (run_id, command, started_at, status) VALUES (?, ?, ?, 'running')",
        [run_id, command, utcnow()],
    )


def finish_run(
    con: duckdb.DuckDBPyConnection, run_id: str, status: str, details: dict[str, Any] | None = None
) -> None:
    con.execute(
        "UPDATE ops.pipeline_run SET finished_at = ?, status = ?, details = ? WHERE run_id = ?",
        [utcnow(), status, json.dumps(details or {}, default=str), run_id],
    )
