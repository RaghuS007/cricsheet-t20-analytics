# Cricket Analytics

Local-first analytics on [Cricsheet](https://cricsheet.org) ball-by-ball data for every T20,
one-day (ODI + domestic 50-over) and multi-day (Test + domestic first-class) match: 23.5k matches,
11.8M deliveries. A sidebar switch keeps T20, ODI and Test stats apart. Stack: DuckDB + dbt + Streamlit, with an optional local LLM
for natural-language questions. Zero cloud cost.

> Match data © Cricsheet, [Open Data Commons Attribution License](https://opendatacommons.org/licenses/by/1-0/).
> Player attributes: Wikidata (CC0) and Wikipedia (CC BY-SA). Credit them in any shared output.

| Doc | What's in it |
|---|---|
| `docs/ARCHITECTURE.md` | Design, tech choices, single-writer strategy, risks |
| `docs/ERD.md` | Star schema, grains, metric definitions |
| `docs/DASHBOARD.md` | KPIs and chart choices per page, and why |
| `docs/RUNBOOK.md` | Daily operations, failures, recovery, Postgres migration |

## 1. One-time setup (Windows, PowerShell)

```powershell
cd C:\Users\raghu\cricket_analytics
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[app,dev]"
```

**Wikimedia contact (needed for player enrichment only).** Wikimedia refuses automated clients
without one. Save it as ASCII; the UTF-8 BOM that Windows PowerShell adds breaks the file:

```powershell
Set-Content -Path .env -Encoding ascii -Value 'CRICKET_HTTP__USER_AGENT="cricket-analytics-pipeline/0.1 (you@example.com)"'
```

**Local LLM (optional, for "Ask").** Install [Ollama](https://ollama.com/download)
(or `winget install Ollama.Ollama`), then:

```powershell
ollama pull qwen2.5-coder:3b     # ~1.9 GB, the default. Measured 7-35 s per answer on this CPU-only laptop
# more accurate, needs ~5 GB free RAM:  ollama pull qwen2.5-coder:7b ; set CRICKET_NLQ__MODEL=qwen2.5-coder:7b in .env
```

## 2. First build (~10 minutes, mostly the first download and load)

```powershell
cricket run-all          # ingest -> transform -> enrich (if contact set) -> DQ gate -> publish
streamlit run app/streamlit_app.py      # http://localhost:8501
```

**One-click start.** Run once:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_shortcut.ps1   # -Remove to undo
```

This adds a **Cricket Analytics** shortcut to the Desktop and Start Menu. It starts the dashboard
in the background (no console window; also starts Ollama if installed), waits until it is ready
(~10 s), and opens the browser. If it is already running, it just opens the browser. Stop it with
**Stop Cricket Analytics** in the Start Menu, or `scripts\stop_dashboard.ps1`. Add `-Lan` to
`scripts\start_dashboard.ps1` to make it reachable from other devices on your network. Output goes
to `logs\streamlit.log`.

To get new matches between scheduled runs, click **Refresh from Cricsheet** at the bottom of
the dashboard sidebar. It runs `cricket run-all --skip-enrich` in the background (about 1–2
minutes) while the pages keep working, then switches to the new data. It is disabled while
another run is in progress and for 10 minutes after a refresh (`dashboard:` in
`config/settings.yaml`). Each run's output goes to `logs/refresh_*.log`.

## 3. Schedule it (daily, current user, no admin)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1 -Time 06:30
Start-ScheduledTask -TaskName CricketAnalytics-RunAll     # optional: run now
```

A failure triggers a desktop notification and a line in `logs/alerts.log`, plus your webhook
if `CRICKET_ALERTS__WEBHOOK_URL` is set in `.env`. Nothing is published, so the dashboard keeps
the last good data.

## Hosting

The dashboard can also run on Streamlit Community Cloud: see [docs/DEPLOY.md](docs/DEPLOY.md). Update its data with `cricket deploy-data`.

## Commands

| Command | What it does |
|---|---|
| `cricket run-all [--skip-enrich] [--force-enrich] [--no-publish]` | Whole pipeline (what the scheduler runs) |
| `cricket ingest [--full] [--rescan] [--zip f --people-csv f --names-csv f]` | Cricsheet → `raw` (incremental, idempotent) |
| `cricket import-sqlserver [--table T]` | Copy the team's SQL Server tables (`mssql.tables`) into `raw_mssql`; needs `pip install -e ".[mssql]"` and `CRICKET_MSSQL__*` in `.env` |
| `cricket transform [--select x] [--export-parquet] [--full-refresh]` | dbt build: staging → core → marts + tests. Incremental (only changed matches are re-parsed); full rebuild weekly, after dbt code/seed changes, or with `--full-refresh` |
| `cricket enrich [--limit N]` | Wikidata / Wikipedia player attributes |
| `cricket review list / approve / reject / export / import` | Manual queue for uncertain player matches |
| `cricket dq` | Data-quality gate (exit 1 on any error) |
| `cricket publish` | New read-only dashboard snapshot |
| `cricket deploy-data` | Upload the published snapshot for the hosted app to the GitHub release `data` ([docs/DEPLOY.md](docs/DEPLOY.md)) |
| `cricket ask "Top 5 run scorers in IPL 2025"` | Natural-language question → guarded SQL → answer |
| `cricket status` | Raw-layer counts and last run |

Exit codes: `0` ok · `1` failed · `2` another run holds the lock.

## Configuration
`config/settings.yaml` holds the defaults. Override any value in `.env` or as an environment
variable: `CRICKET_<SECTION>__<KEY>`, e.g. `CRICKET_DUCKDB__MEMORY_LIMIT=4GB`.
Secrets (webhook URL, your contact) belong in `.env` only. It is git-ignored.

## Tests

```powershell
pytest              # 120 unit/integration tests (pages + NL examples run against your snapshot if present)
pytest -m e2e       # whole pipeline on the 12-match fixture in a temp dir (~25 s)
ruff check src tests app
```

CI (`.github/workflows/ci.yml`) runs lint, the unit tests, the e2e test, and then builds a fixture
snapshot and runs every dashboard page and NL guardrail test against it. It needs no network data
and no secrets.

## Repository layout
`src/cricket/`: `ingest/` (Phase 1), `enrich/` (Phase 3), `publish/`, `dq/`, `nlq/`, `orchestrate.py`, `cli.py`.
`dbt/`: models (staging/intermediate/core/marts), seeds (aliases, rules), tests.
`app/`: Streamlit (`streamlit_app.py`, `views/`, `lib/`).
`tests/`: unit, e2e and fixtures. `scripts/`: Task Scheduler.
`data/` and `logs/`: generated, git-ignored.
