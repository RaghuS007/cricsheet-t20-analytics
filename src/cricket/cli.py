"""`cricket` command-line entrypoint. Later phases add transform/enrich/dq/publish/ask/run-all."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Annotated

import duckdb
import typer

from cricket.config import get_settings
from cricket.db import PipelineLockedError, WarehouseBusyError
from cricket.logging_setup import new_run_id, setup_logging

app = typer.Typer(no_args_is_help=True, add_completion=False, help="Cricket analytics pipeline")
log = logging.getLogger("cricket.cli")


@app.callback()
def main(log_level: Annotated[str, typer.Option(help="DEBUG, INFO, WARNING")] = "INFO") -> None:
    settings = get_settings()
    setup_logging(settings.path(settings.paths.logs_dir), log_level)


@app.command()
def ingest(
    full: Annotated[bool, typer.Option("--full", help="Force a full scan of all_json.zip")] = False,
    rescan: Annotated[bool, typer.Option(
        "--rescan", help="Ignore the manifest and re-evaluate every file (after changing scope)")] = False,
    zip_path: Annotated[Path | None, typer.Option(
        "--zip", exists=True, dir_okay=False, help="Load a local Cricsheet zip (offline)")] = None,
    no_registry: Annotated[bool, typer.Option("--no-registry", help="Skip people/names CSVs")] = False,
    people_csv: Annotated[Path | None, typer.Option(
        "--people-csv", exists=True, dir_okay=False, help="Local people.csv (with --zip)")] = None,
    names_csv: Annotated[Path | None, typer.Option(
        "--names-csv", exists=True, dir_okay=False, help="Local names.csv (with --zip)")] = None,
) -> None:
    """Download Cricsheet data and load new/changed T20 matches into raw."""
    from cricket.ingest.pipeline import run_ingest

    run_id = new_run_id()
    try:
        local_registry = {t: p for t, p in (("people_registry", people_csv),
                                            ("names_registry", names_csv)) if p is not None}
        summary = run_ingest(get_settings(), run_id, force_full=full, rescan=rescan,
                             local_zip=zip_path, local_registry=local_registry,
                             include_registry=not no_registry)
    except (PipelineLockedError, WarehouseBusyError) as exc:
        log.error(str(exc))
        raise typer.Exit(code=2) from exc
    except Exception:
        log.exception("ingest failed")
        raise typer.Exit(code=1) from None
    typer.echo(json.dumps(summary.get("totals", {}), indent=2, default=str))


@app.command("import-sqlserver")
def import_sqlserver(
    table: Annotated[list[str] | None, typer.Option(
        "--table", help="Source table (repeatable); default: mssql.tables in settings")] = None,
) -> None:
    """Copy tables from SQL Server (CRICKET_MSSQL__* in .env) into the warehouse's raw_mssql schema."""
    from cricket.ingest.mssql import MssqlImportError, run_mssql_import

    try:
        summary = run_mssql_import(get_settings(), new_run_id(), tables=table or None)
    except (PipelineLockedError, WarehouseBusyError) as exc:
        log.error(str(exc))
        raise typer.Exit(code=2) from exc
    except MssqlImportError as exc:
        log.error(str(exc))
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(summary, indent=2, default=str))


@app.command()
def transform(
    select: Annotated[str | None, typer.Option(help="dbt selector, e.g. 'marts' or 'fact_delivery+'")] = None,
    export_parquet: Annotated[bool, typer.Option(
        "--export-parquet", help="Also write marts/core to data/exports/parquet")] = False,
    full_refresh: Annotated[bool, typer.Option(
        "--full-refresh", help="Rebuild every table from all matches (default: changed matches only)")] = False,
) -> None:
    """Build staging -> core -> marts with dbt and run all data tests."""
    from cricket.transform import TransformError, run_transform

    run_id = new_run_id()
    try:
        summary = run_transform(get_settings(), run_id, select=select, export_parquet=export_parquet,
                                full_refresh=full_refresh)
    except (PipelineLockedError, WarehouseBusyError) as exc:
        log.error(str(exc))
        raise typer.Exit(code=2) from exc
    except TransformError as exc:
        log.error(str(exc))
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(summary, indent=2, default=str))


@app.command()
def enrich(
    limit: Annotated[int | None, typer.Option(help="Only the N most-capped players (sampling)")] = None,
    skip_fuzzy: Annotated[bool, typer.Option("--skip-fuzzy", help="ID joins only")] = False,
    skip_wikipedia: Annotated[bool, typer.Option("--skip-wikipedia", help="Wikidata only")] = False,
) -> None:
    """Match players to Wikidata/Wikipedia and fetch DOB, hand, bowling style, role, nationality."""
    from cricket.enrich.http import HttpError
    from cricket.enrich.pipeline import EnrichError, run_enrich

    run_id = new_run_id()
    try:
        summary = run_enrich(get_settings(), run_id, limit=limit, skip_fuzzy=skip_fuzzy,
                             skip_wikipedia=skip_wikipedia)
    except (PipelineLockedError, WarehouseBusyError) as exc:
        log.error(str(exc))
        raise typer.Exit(code=2) from exc
    except (EnrichError, HttpError) as exc:
        log.error(str(exc))
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(summary, indent=2, default=str))
    typer.echo("Next: `cricket transform` to apply attributes to dim_player; "
               "`cricket review list` for uncertain matches.")


@app.command()
def publish() -> None:
    """Build a new read-only serving snapshot for the dashboard and repoint CURRENT to it."""
    from cricket.publish.snapshot import PublishError
    from cricket.publish.snapshot import publish as do_publish

    run_id = new_run_id()
    try:
        summary = do_publish(get_settings(), run_id)
    except (PipelineLockedError, WarehouseBusyError) as exc:
        log.error(str(exc))
        raise typer.Exit(code=2) from exc
    except PublishError as exc:
        log.error(str(exc))
        raise typer.Exit(code=1) from exc
    except Exception:
        log.exception("publish failed; CURRENT still points at the previous snapshot")
        raise typer.Exit(code=1) from None
    summary.pop("tables", None)
    typer.echo(json.dumps(summary, indent=2, default=str))


@app.command("deploy-data")
def deploy_data() -> None:
    """Upload the published snapshot for the hosted app to the GitHub release `data`
    (needs the gh CLI, logged in)."""
    from cricket.deploy import DeployError, upload

    try:
        manifest = upload(get_settings())
    except DeployError as exc:
        log.error(str(exc))
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(manifest, indent=2, default=str))


@app.command()
def dq() -> None:
    """Data-quality gate (exit 1 on any ERROR check). Results go to ops.dq_results."""
    from cricket.dq.checks import run_dq

    summary = run_dq(get_settings(), new_run_id())
    typer.echo(json.dumps({k: summary[k] for k in ("ok", "checks")} |
                          {"errors": [e["check_name"] for e in summary["errors"]],
                           "warnings": [w["check_name"] for w in summary["warnings"]]}, indent=2))
    if not summary["ok"]:
        raise typer.Exit(code=1)


@app.command("run-all")
def run_all_cmd(
    skip_enrich: Annotated[bool, typer.Option("--skip-enrich")] = False,
    force_enrich: Annotated[bool, typer.Option("--force-enrich", help="Enrich even if not due")] = False,
    no_publish: Annotated[bool, typer.Option("--no-publish", help="Stop after the DQ gate")] = False,
    full_refresh: Annotated[bool, typer.Option(
        "--full-refresh", help="Rebuild every dbt table from all matches (default: changed matches only)")] = False,
) -> None:
    """ingest -> transform -> enrich (weekly) -> dq gate -> publish. For the scheduler."""
    from cricket.dq.alerts import notify
    from cricket.orchestrate import PipelineFailed, run_all

    settings = get_settings()
    run_id = new_run_id()
    try:
        summary = run_all(settings, run_id, skip_enrich=skip_enrich, force_enrich=force_enrich,
                          publish=not no_publish, full_refresh=full_refresh)
    except PipelineLockedError as exc:
        notify(settings, "Cricket pipeline: skipped", str(exc), severity="warn")
        raise typer.Exit(code=2) from exc
    except PipelineFailed as exc:
        notify(settings, "Cricket pipeline FAILED", f"{exc} (run {run_id}; see logs/pipeline.jsonl)")
        raise typer.Exit(code=1) from exc
    except Exception as exc:
        log.exception("run-all crashed")
        notify(settings, "Cricket pipeline CRASHED", f"{exc!r} (run {run_id})")
        raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(summary, indent=2, default=str))


@app.command()
def ask(question: Annotated[str, typer.Argument(help="e.g. 'Top 5 run scorers in IPL 2025'")]) -> None:
    """Answer a question with SQL generated by the local LLM (Ollama), read-only and guarded."""
    from cricket.nlq.engine import NlqError, open_current_snapshot
    from cricket.nlq.engine import ask as nl_ask

    settings = get_settings()
    try:
        con = open_current_snapshot(settings)
    except NlqError as exc:
        log.error(str(exc))
        raise typer.Exit(code=1) from exc
    with con:
        res = nl_ask(question, settings, con)
    if res.sql:
        typer.echo(f"\nSQL:\n{res.sql}\n")
    if not res.ok:
        typer.echo(f"Could not answer: {res.error}")
        raise typer.Exit(code=1)
    typer.echo(res.df.to_string(index=False, max_rows=50))
    typer.echo(f"\n({len(res.df)} rows, {res.elapsed_s:.1f}s, {res.model}; verify before relying on it)")


review_app = typer.Typer(no_args_is_help=True, help="Manual review queue for uncertain player matches")
app.add_typer(review_app, name="review")


def _queue():
    from cricket.enrich.review_queue import ReviewQueue

    s = get_settings()
    return ReviewQueue(s.path(s.enrich.review_db))


def _reviewer() -> str:
    import getpass

    return getpass.getuser()


@review_app.command("list")
def review_list(
    status: Annotated[str, typer.Option(help="pending | approved | rejected")] = "pending",
    limit: int = 30,
) -> None:
    """Show candidates waiting for a decision (highest score first)."""
    q = _queue()
    typer.echo(f"counts: {q.counts()}")
    for r in q.list(status, limit):
        ev = json.loads(r["evidence"] or "{}")
        typer.echo(
            f"{r['score'] or 0:.2f}  {r['player_key']}  {r['player_name'] or '':<22} -> "
            f"{r['wikidata_qid']:<11} {r['candidate_label'] or '':<28} "
            f"name={ev.get('name_score', '-')} gender={ev.get('gender', '-')} "
            f"country={ev.get('country', '-')} dob={ev.get('dob', '-')} {ev.get('reason', '')}"
        )
        typer.echo(f"      https://www.wikidata.org/wiki/{r['wikidata_qid']}")


@review_app.command("approve")
def review_approve(player_key: str, qid: str, note: str | None = None) -> None:
    """Accept QID as this player's identity (works for QIDs not in the queue too)."""
    _queue().decide(player_key, qid, "approved", by=_reviewer(), note=note)
    typer.echo(f"approved {player_key} -> {qid}; applied on the next `cricket enrich`")


@review_app.command("reject")
def review_reject(player_key: str, qid: str, note: str | None = None) -> None:
    """Mark QID as NOT this player (it will never be auto-accepted for them)."""
    _queue().decide(player_key, qid, "rejected", by=_reviewer(), note=note)
    typer.echo(f"rejected {player_key} -> {qid}")


@review_app.command("export")
def review_export(path: Path, status: str = "pending") -> None:
    """Write the queue to CSV (edit the status column in Excel, then `review import`)."""
    typer.echo(f"wrote {_queue().export_csv(path, status)} rows to {path}")


@review_app.command("import")
def review_import(path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)]) -> None:
    """Apply approved/rejected statuses from an edited CSV."""
    typer.echo(f"applied {_queue().import_csv(path, by=_reviewer())} decisions")


@app.command()
def status() -> None:
    """Show raw-layer counts (opens the warehouse read-only)."""
    s = get_settings()
    wh = s.path(s.paths.warehouse)
    if not wh.exists():
        typer.echo("No warehouse yet. Run: cricket ingest")
        raise typer.Exit(code=0)
    try:
        con = duckdb.connect(str(wh), read_only=True)
    except duckdb.IOException as exc:
        typer.echo("Warehouse is busy (a pipeline run is writing). Try again shortly.")
        raise typer.Exit(code=2) from exc
    with con:
        rows = con.execute(
            """
            SELECT match_type, gender, count(*) AS matches,
                   min(match_start_date) AS first, max(match_start_date) AS last
            FROM raw.match_json WHERE removed_from_source_at IS NULL
            GROUP BY ALL ORDER BY ALL
            """
        ).fetchall()
        typer.echo(f"{'type':<6}{'gender':<8}{'matches':>8}  first       last")
        for r in rows:
            typer.echo(f"{r[0]:<6}{r[1] or '-':<8}{r[2]:>8}  {r[3]}  {r[4]}")
        last = con.execute(
            "SELECT run_id, status, started_at, finished_at FROM ops.pipeline_run "
            "ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        typer.echo(f"last run: {last}")


if __name__ == "__main__":
    app()
