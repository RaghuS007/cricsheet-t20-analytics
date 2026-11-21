"""Run dbt (staging -> core -> marts + tests) under the pipeline lock, and export Parquet.

dbt is invoked in-process through dbtRunner (no subprocess and no PATH issues on Windows). The
pipeline lock is held for the whole run, so a scheduled ingest can never write while dbt
rebuilds tables. Our own DuckDB connection is only opened briefly before and after dbt to
record the run: one process must not hold two differently-configured connections to the same
file.
"""

from __future__ import annotations

import logging
import os
from collections import Counter
from pathlib import Path
from typing import Any

from cricket.config import PROJECT_ROOT, Settings
from cricket.db import finish_run, pipeline_lock, start_run, writer_connection

log = logging.getLogger(__name__)

DBT_DIR = PROJECT_ROOT / "dbt"


class TransformError(RuntimeError):
    pass


def _dbt_env(settings: Settings) -> None:
    os.environ["CRICKET_WAREHOUSE_PATH"] = settings.path(settings.paths.warehouse).as_posix()
    os.environ["CRICKET_DUCKDB__MEMORY_LIMIT"] = settings.duckdb.memory_limit
    os.environ.setdefault("DBT_SEND_ANONYMOUS_USAGE_STATS", "false")  # no telemetry


def _invoke(args: list[str]) -> tuple[bool, dict[str, int]]:
    from dbt.cli.main import dbtRunner  # heavy import, keep it lazy

    full = [*args, "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)]
    log.info("dbt %s", " ".join(args))
    res = dbtRunner().invoke(full)
    counts: Counter[str] = Counter()
    results = getattr(res.result, "results", None) or []
    for r in results:
        counts[str(getattr(r, "status", "unknown")).lower()] += 1
    if res.exception is not None:
        log.error("dbt raised: %r", res.exception)
    return bool(res.success), dict(counts)


def run_transform(
    settings: Settings,
    run_id: str,
    *,
    select: str | None = None,
    export_parquet: bool = False,
) -> dict[str, Any]:
    """`dbt build --full-refresh` (all models are tables, so full refresh only matters for
    seeds whose columns changed), then optionally export marts/core to Parquet."""
    _dbt_env(settings)
    args = ["build", "--full-refresh"]
    if select:
        args += ["--select", select]

    summary: dict[str, Any] = {"run_id": run_id, "args": args}
    with pipeline_lock(settings):
        with writer_connection(settings, acquire_lock=False) as con:
            start_run(con, run_id, "transform")
        ok = False
        try:
            ok, counts = _invoke(args)
            summary["dbt"] = counts
            if ok and export_parquet:
                summary["parquet_dir"] = str(export_parquet_files(settings))
        finally:
            with writer_connection(settings, acquire_lock=False) as con:
                finish_run(con, run_id, "success" if ok else "failed", summary)
    if not ok:
        raise TransformError(f"dbt build failed: {summary.get('dbt')}")
    return summary


def export_parquet_files(settings: Settings) -> Path:
    """Write marts + core tables to data/exports/parquet/<schema>/<table>.parquet (ZSTD)."""
    out = settings.path(Path("data/exports/parquet"))
    for schema in ("marts", "core"):
        (out / schema).mkdir(parents=True, exist_ok=True)
    ok, _ = _invoke([
        "run-operation", "export_parquet",
        "--args", f"{{out_dir: '{out.as_posix()}', include_core: true}}",
    ])
    if not ok:
        raise TransformError("Parquet export failed")
    return out
