"""Ingest orchestration: decide full vs incremental, download, load, record everything.

Mode selection:
  * full        : first run, --full, or no completed full scan within `full_refresh_days`.
                  Loads all_json.zip (with removal flags) and then the recent zip.
  * incremental : the recent zip only (recently_added_7_json.zip).
A zip whose content was already loaded successfully is skipped (304 / same sha256).
"""

from __future__ import annotations

import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import duckdb
import httpx

from cricket.config import Settings
from cricket.db import finish_run, start_run, utcnow, writer_connection
from cricket.ingest.download import (
    DownloadResult,
    PriorDownload,
    download_file,
    make_client,
    prune_versions,
)
from cricket.ingest.load_raw import load_zip
from cricket.ingest.registry import load_registry_csv, table_exists

log = logging.getLogger(__name__)


# --- raw.download_log helpers ------------------------------------------------------------------


def _prior(con: duckdb.DuckDBPyConnection, url: str) -> tuple[PriorDownload | None, bool]:
    """Latest good download for `url`, and whether that exact content was already loaded."""
    row = con.execute(
        """
        SELECT local_path, etag, last_modified, sha256
        FROM raw.download_log
        WHERE url = ? AND status <> 'failed' AND local_path IS NOT NULL
        ORDER BY started_at DESC LIMIT 1
        """,
        [url],
    ).fetchone()
    if not row:
        return None, False
    prior = PriorDownload(Path(row[0]), row[1], row[2], row[3])
    loaded = con.execute(
        "SELECT count(*) > 0 FROM raw.download_log WHERE url = ? AND sha256 = ? AND loaded_at IS NOT NULL",
        [url, row[3]],
    ).fetchone()[0]
    return prior, bool(loaded)


def _log_download(con, run_id: str, url: str, started, res: DownloadResult | None,
                  error: str | None = None) -> None:
    con.execute(
        """
        INSERT OR REPLACE INTO raw.download_log
            (run_id, url, status, http_status, local_path, etag, last_modified, sha256, bytes,
             started_at, finished_at, error)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            run_id, url,
            res.status if res else "failed",
            res.http_status if res else None,
            str(res.local_path) if res else None,
            res.etag if res else None,
            res.last_modified if res else None,
            res.sha256 if res else None,
            res.bytes if res else None,
            started, utcnow(), error,
        ],
    )


def _mark_loaded(con, run_id: str, url: str) -> None:
    con.execute("UPDATE raw.download_log SET loaded_at = ? WHERE run_id = ? AND url = ?",
                [utcnow(), run_id, url])


def _needs_full(con: duckdb.DuckDBPyConnection, settings: Settings, full_url: str) -> bool:
    """True if no completed full scan within full_refresh_days. A 304 for an already-loaded zip
    counts as completed: the archive was checked and is unchanged."""
    last = con.execute(
        """
        SELECT max(d.finished_at)
        FROM raw.download_log d
        WHERE d.url = ? AND d.status <> 'failed'
          AND EXISTS (SELECT 1 FROM raw.download_log l
                      WHERE l.url = d.url AND l.sha256 = d.sha256 AND l.loaded_at IS NOT NULL)
        """,
        [full_url],
    ).fetchone()[0]
    if last is None:
        return True
    return utcnow() - last > timedelta(days=settings.cricsheet.full_refresh_days)


# --- steps -------------------------------------------------------------------------------------


def _fetch_and_load_zip(con, settings, client, run_id, url, *, full_scan, rescan) -> dict[str, Any]:
    started = utcnow()
    prior, already_loaded = _prior(con, url)
    try:
        res = download_file(url, settings.path(settings.paths.raw_zip_dir), client=client,
                            prior=prior, max_retries=settings.http.max_retries)
    except Exception as exc:
        _log_download(con, run_id, url, started, None, error=repr(exc))
        raise
    _log_download(con, run_id, url, started, res)

    if res.status != "downloaded" and already_loaded and not rescan:
        log.info("skip load: %s already loaded (%s)", res.local_path.name, res.status)
        _mark_loaded(con, run_id, url)  # still counts as a completed check of this source
        return {"url": url, "download": res.status, "load": "skipped"}

    stats = load_zip(con, res.local_path, settings=settings, run_id=run_id,
                     full_scan=full_scan, rescan=rescan)
    _mark_loaded(con, run_id, url)
    prune_versions(settings.path(settings.paths.raw_zip_dir), url,
                   settings.cricsheet.keep_zip_versions)
    return {"url": url, "download": res.status, "load": stats.as_dict()}


def _fetch_and_load_registry(con, settings, client, run_id, url, table) -> dict[str, Any]:
    started = utcnow()
    prior, already_loaded = _prior(con, url)
    try:
        res = download_file(url, settings.path(settings.paths.registry_dir), client=client,
                            prior=prior, max_retries=settings.http.max_retries)
    except Exception as exc:
        _log_download(con, run_id, url, started, None, error=repr(exc))
        raise
    _log_download(con, run_id, url, started, res)
    if res.status != "downloaded" and already_loaded and table_exists(con, "raw", table):
        _mark_loaded(con, run_id, url)
        return {"url": url, "download": res.status, "rows": "skipped"}
    rows = load_registry_csv(con, res.local_path, table, source_sha256=res.sha256)
    _mark_loaded(con, run_id, url)
    prune_versions(settings.path(settings.paths.registry_dir), url,
                   settings.cricsheet.keep_zip_versions)
    return {"url": url, "download": res.status, "rows": rows}


def run_ingest(
    settings: Settings,
    run_id: str,
    *,
    force_full: bool = False,
    rescan: bool = False,
    local_zip: Path | None = None,
    local_registry: dict[str, Path] | None = None,
    include_registry: bool = True,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    cs = settings.cricsheet
    full_url, inc_url = cs.url(cs.full_zip), cs.url(cs.incremental_zip)
    summary: dict[str, Any] = {"run_id": run_id, "steps": []}
    own_client = client is None
    client = client or make_client(settings)

    with writer_connection(settings) as con:
        start_run(con, run_id, "ingest")
        try:
            if local_zip is not None:
                # Offline/manual load. Treated as partial: never flags removals.
                stats = load_zip(con, local_zip, settings=settings, run_id=run_id,
                                 full_scan=False, rescan=rescan)
                summary["mode"] = "local_zip"
                summary["steps"].append({"zip": str(local_zip), "load": stats.as_dict()})
                # Offline registry (CI / air-gapped): {"people_registry": path, "names_registry": path}
                for table, path in (local_registry or {}).items():
                    from cricket.ingest.download import sha256_file
                    rows = load_registry_csv(con, path, table, source_sha256=sha256_file(path))
                    summary["steps"].append({"registry": str(path), "rows": rows})
            else:
                full = force_full or _needs_full(con, settings, full_url)
                summary["mode"] = "full" if full else "incremental"
                log.info("ingest mode: %s", summary["mode"])
                urls = [(full_url, True), (inc_url, False)] if full else [(inc_url, False)]
                for url, is_full in urls:
                    summary["steps"].append(
                        _fetch_and_load_zip(con, settings, client, run_id, url,
                                            full_scan=is_full, rescan=rescan)
                    )
                if include_registry:
                    for path, table in ((cs.people_csv, "people_registry"),
                                        (cs.names_csv, "names_registry")):
                        summary["steps"].append(
                            _fetch_and_load_registry(con, settings, client, run_id,
                                                     cs.url(path), table)
                        )
            summary["totals"] = dict(zip(
                ["matches_active", "matches_removed", "history_rows", "manifest_rows"],
                con.execute(
                    """SELECT (SELECT count(*) FROM raw.match_json WHERE removed_from_source_at IS NULL),
                              (SELECT count(*) FROM raw.match_json WHERE removed_from_source_at IS NOT NULL),
                              (SELECT count(*) FROM raw.match_json_history),
                              (SELECT count(*) FROM raw.ingest_manifest)"""
                ).fetchone(),
                strict=True,
            ))
            finish_run(con, run_id, "success", summary)
            con.execute("CHECKPOINT")
        except Exception as exc:
            finish_run(con, run_id, "failed", {**summary, "error": repr(exc)})
            raise
        finally:
            if own_client:
                client.close()
    return summary
