# Runbook

## What runs, when
`CricketAnalytics-RunAll` (Windows Task Scheduler, daily 06:30, current user):

```
cricket run-all
  ingest       recently_added_7 (daily); all_json full reconcile every 7 days      ~3 s / ~8 min
  transform    dbt build, incremental (changed matches only), ~130 tests      ~45 s (full ~3.5 min)
  enrich       weekly, only if a Wikimedia contact is set                        ~15-25 min first time
  transform    dim_player and downstream (only after enrich)
  dq           20 checks -> ops.dq_results; any ERROR stops here                  <1 s
  publish      new snapshot -> data/serving, CURRENT repointed                   ~15 s
```

Measured on the full data (Nov 2026): **~67 s** for a day with no enrichment.
- Network steps retry once after 2 minutes.
- If the laptop was asleep at 06:30, the task runs at the next wake (`StartWhenAvailable`).

## Where to look

| Question | Look at |
|---|---|
| Did last night work? | `Get-ScheduledTaskInfo CricketAnalytics-RunAll` (LastTaskResult 0 = ok), or `cricket status` |
| Why did it fail? | `logs/alerts.log` (one line per alert), then `logs/pipeline.jsonl` filtered by that `run_id` |
| Which data-quality check? | `SELECT * FROM ops.dq_results WHERE NOT passed ORDER BY checked_at DESC` |
| Run history | `SELECT * FROM ops.pipeline_run ORDER BY started_at DESC` |
| What did the AI answer? | `logs/nlq_audit.jsonl` (every question, generated SQL, outcome) |
| dbt detail | `dbt/target/run_results.json`, `dbt/logs/dbt.log` |

To query the warehouse by hand, open it **read-only**, or the next run fails with exit 2:
`duckdb.connect('data/warehouse/cricket.duckdb', read_only=True)`

## Common failures

| Symptom | Cause | Fix |
|---|---|---|
| Exit 2 / "another process has it open" | DBeaver, a notebook or a second run has the warehouse open | Close it, then re-run. Every step is idempotent |
| `ingest` failed: network | Cricsheet unreachable | Nothing to do: the next run catches up (7-day window) |
| `enrich` 403 "robot policy" | No or invalid contact in `CRICKET_HTTP__USER_AGENT` | Fix `.env` (ASCII, no BOM) |
| DQ `row_count:*` failed | Data shrank more than 1% vs the last good run | Investigate before forcing: usually a truncated download. `cricket ingest --full` then `cricket run-all` |
| DQ `matches_raw_vs_core` | Ingest ran but transform didn't | `cricket transform` |
| DQ `runs:target_equals_first_innings_plus_one` | More than 50 target mismatches | Likely a modelling regression: check recent dbt changes |
| dbt seed error after editing a CSV | Seed columns changed | Editing a seed triggers a full rebuild automatically; check the CSV header, or run `cricket transform --full-refresh` |
| Tables look out of step with raw (e.g. `matches_raw_vs_core` fails) | Incremental build missed something | `cricket transform --full-refresh` rebuilds everything from raw |
| Dashboard shows old data | Publish didn't run (DQ gate) or was skipped | `cricket dq` to see why, then `cricket publish` |
| Sidebar says "Last refresh failed at <step>" | Dashboard refresh hit a network or data-quality error; nothing was published | Open the `logs/refresh_*.log` it names. Same fixes as the rows above |
| Refresh button stays disabled | Another pipeline run holds the lock, or the 10-minute cooldown | Wait; `logs/refresh_state.json` shows the current state |
| "Ask" says Ollama not running | Ollama service stopped / model missing | Start Ollama; `ollama pull qwen2.5-coder:3b` |

## Recovery

- **Roll back the dashboard.** Put an older snapshot name into `data/serving/CURRENT`. The last 3 are kept.
- **Rebuild everything from scratch.** Raw zips are kept in `data/raw/zips`. Delete `data/warehouse/cricket.duckdb`, then:
  ```powershell
  cricket ingest --zip (Get-ChildItem data\raw\zips\all_json__*.zip | Sort-Object Name | Select-Object -Last 1).FullName
  cricket run-all
  ```
- **Bad enrichment match.**
  - `cricket review reject <player_key> <QID>`, or put a row in `dbt/seeds/player_overrides.csv`.
  - Then `cricket run-all --force-enrich`.
- **Team IPL database changed on SQL Server.** Run `cricket import-sqlserver`, then `cricket run-all`
  (or the dashboard refresh button) to rebuild and publish. The dbt test
  `team_db_one_captain_one_keeper_per_side` warns if a captain or keeper can't be placed.
- **Corrected Cricsheet match.** Handled automatically: the old version goes to `raw.match_json_history`.

## Moving to PostgreSQL later
Do this when several people need to *write* (e.g. the review queue grows into an editing app), or for a hosted, logged-in dashboard.
1. Keep DuckDB as the transform engine. Change only `publish` to write the marts into Postgres:
   ```sql
   ATTACH 'postgresql://user@host/db' AS pg (TYPE postgres);
   CREATE OR REPLACE TABLE pg.marts.x AS SELECT * FROM marts.x;
   ```
2. Point `app/lib/data.py` at Postgres (psycopg). The marts SQL is ANSI apart from `FILTER`, which Postgres also supports.
3. Move the review queue from SQLite to a Postgres table.

The dbt project, the tests and the ingestion stay as they are.

## Security notes
- The dashboard has **no authentication**. `--server.address 0.0.0.0` exposes it to your whole network.
- Text-to-SQL is read-only by construction:
  - an allowlist of 14 tables;
  - one `SELECT` only;
  - no file, network or extension functions;
  - a forced `LIMIT` and a 20 s timeout;
  - a DuckDB connection with external access disabled and configuration locked.

  Answers still come from a language model, so the SQL is always shown for checking.
- Secrets (contact, webhook) live in `.env` only. The Wikimedia contact is sent only to Wikimedia.
