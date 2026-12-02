"""`cricket run-all`: the whole pipeline as one unattended, idempotent command.

    ingest -> transform -> [enrich -> transform dim_player+] -> dq gate -> publish

  * Holds the pipeline lock for the whole run (re-entrant), so a manual command can't sneak in
    between steps.
  * Network steps (ingest, enrich) retry once after `retry_wait_s`.
  * Enrichment runs every `enrich_every_days`, and only when a Wikimedia contact is configured.
  * DQ errors stop the run BEFORE publish: the dashboard keeps serving the last good snapshot.
  * Any failure triggers an alert (log + toast + optional webhook). Exit code 1.
Every step is idempotent, so the fix for a failed night is simply to run it again.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from cricket.config import Settings
from cricket.db import pipeline_lock, utcnow, writer_connection

log = logging.getLogger(__name__)


class PipelineFailed(RuntimeError):
    pass


def _has_contact(settings: Settings) -> bool:
    ua = settings.http.user_agent
    return "@" in ua or "http" in ua.lower()


def _enrich_due(settings: Settings) -> bool:
    with writer_connection(settings) as con:
        last = con.execute("""SELECT max(finished_at) FROM ops.pipeline_run
                              WHERE command = 'enrich' AND status = 'success'""").fetchone()[0]
    return last is None or utcnow() - last >= timedelta(days=settings.orchestration.enrich_every_days)


def run_all(settings: Settings, run_id: str, *, skip_enrich: bool = False, force_enrich: bool = False,
            publish: bool = True, full_refresh: bool = False) -> dict[str, Any]:
    from cricket.dq.checks import run_dq
    from cricket.enrich.pipeline import run_enrich
    from cricket.ingest.pipeline import run_ingest
    from cricket.publish.snapshot import publish as do_publish
    from cricket.transform import run_transform

    cfg = settings.orchestration
    summary: dict[str, Any] = {"run_id": run_id, "steps": {}}

    def step(name: str, fn: Callable[[], Any], *, retries: int = 0) -> Any:
        for attempt in range(retries + 1):
            t0 = time.monotonic()
            try:
                log.info("== step %s (attempt %d)", name, attempt + 1)
                result = fn()
                summary["steps"][name] = {"status": "ok", "seconds": round(time.monotonic() - t0, 1)}
                return result
            except Exception as exc:  # noqa: BLE001 - recorded and re-raised below
                summary["steps"][name] = {"status": "failed", "error": repr(exc),
                                          "seconds": round(time.monotonic() - t0, 1)}
                if attempt < retries:
                    log.warning("step %s failed (%r); retrying in %.0fs", name, exc, cfg.retry_wait_s)
                    time.sleep(cfg.retry_wait_s)
                    continue
                raise PipelineFailed(f"step '{name}' failed: {exc!r}") from exc

    with pipeline_lock(settings):
        step("ingest", lambda: run_ingest(settings, f"{run_id}.ingest"), retries=cfg.step_retries)
        step("transform", lambda: run_transform(settings, f"{run_id}.transform", full_refresh=full_refresh))

        if skip_enrich:
            summary["steps"]["enrich"] = {"status": "skipped", "reason": "--skip-enrich"}
        elif not _has_contact(settings):
            summary["steps"]["enrich"] = {"status": "skipped",
                                          "reason": "no Wikimedia contact in CRICKET_HTTP__USER_AGENT"}
            log.warning("enrichment skipped: set a contact in .env (see README, Phase 3)")
        elif force_enrich or _enrich_due(settings):
            step("enrich", lambda: run_enrich(settings, f"{run_id}.enrich"), retries=cfg.step_retries)
            step("transform_enriched", lambda: run_transform(settings, f"{run_id}.transform2",
                                                             select="stg_enrich__player_attributes+"))
        else:
            summary["steps"]["enrich"] = {"status": "skipped", "reason": "not due"}

        dq = step("dq", lambda: run_dq(settings, f"{run_id}.dq"))
        summary["dq"] = {"ok": dq["ok"], "errors": len(dq["errors"]), "warnings": len(dq["warnings"])}
        if not dq["ok"]:
            names = ", ".join(e["check_name"] for e in dq["errors"])
            raise PipelineFailed(f"data-quality gate failed ({names}); NOT published")

        if publish:
            pub = step("publish", lambda: do_publish(settings, f"{run_id}.publish"))
            summary["snapshot"] = pub.get("snapshot")
    return summary
