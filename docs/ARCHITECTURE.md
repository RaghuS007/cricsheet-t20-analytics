# Cricket Analytics Platform — Phase 0: Architecture

> Status: Phase 0 (design). Code arrives in Phases 1–5.
> Data: Cricsheet (https://cricsheet.org), licensed under the **Open Data Commons Attribution License (ODC-BY)**.
> Any public use must credit Cricsheet and state the license. The dashboard footer will do this.

---

## 1. Decisions captured so far

| Topic | Decision | Source |
|---|---|---|
| Scope | **All T20**: `info.match_type IN ('T20','IT20')`, men + women, internationals + franchise leagues | You chose this |
| Users | **You + a few interns**, local/LAN Streamlit; also hosted on Streamlit Community Cloud ([DEPLOY.md](DEPLOY.md)) | You chose this |
| Machine | Not given. **Assumed: Windows 11, 16 GB RAM, CPU only.** Every resource setting lives in `config/settings.yaml` | Assumption |
| Python | 3.12 (installed: 3.12.10) | Checked |
| Ollama | Not installed yet. Phase 5 covers setup | Checked |

### Assumptions (tell me if any are wrong)
1. **Bootstrap from `all_json.zip`** (~23k matches, all formats) and filter to T20/IT20 *while loading*. This catches every T20, whichever per-competition zip it sits in. **Measured in Phase 1: 14,745 matches** (T20 male 10,792, T20 female 3,633, IT20 320). Cricsheet's `T20` type also covers domestic and franchise T20s, which `t20s_json.zip` (5,849) does not hold, so loading from the full archive was the right call.
2. **Daily increments use `recently_added_7_json.zip`.** A 7-day window means a missed run or two loses nothing. A **weekly full reconcile** re-checks `all_json.zip` with a conditional GET (ETag / Last-Modified), so it is only re-downloaded when it has changed. That picks up Cricsheet's back-corrections to older matches.
3. **The Hundred is included.** Cricsheet tags it `T20` with `balls_per_over = 5`. It gets its own phase rules (see §6) rather than being forced into 6-ball overs.
4. **Women's cricket is included**, and `gender` is a first-class filter on every dashboard page.
5. **Cricsheet withholds every match involving Afghanistan men and the Afghanistan Premier League** (https://cricsheet.org/withheld-matches; 329 when it began in November 2024, growing with each new match). They will be missing from the data, and the dashboard will say so.
6. **Super-over deliveries** are stored but **excluded from career and season aggregates by default**. Each mart has an `include_super_overs` variant flag.

---

## 2. Architecture diagram

```mermaid
flowchart LR
    subgraph SRC["Sources"]
        CS_ALL["Cricsheet<br/>all_json.zip<br/>(weekly, conditional GET)"]
        CS_REC["Cricsheet<br/>recently_added_7_json.zip<br/>(daily)"]
        CS_REG["Cricsheet register<br/>people.csv / names.csv"]
        WD["Wikidata SPARQL<br/>(CC0)"]
        WP["Wikipedia MediaWiki API<br/>infobox (CC BY-SA)"]
    end

    subgraph ORCH["Orchestration: Windows Task Scheduler -> `cricket run-all` (Typer CLI)<br/>file lock = single writer"]
        direction LR
        ING["1. ingest<br/>download + hash + filter T20"]
        ENR["3. enrich<br/>ID join -> fuzzy match -> review queue"]
        DBT["2/4. dbt build<br/>models + tests"]
        DQ["5. DQ checks<br/>+ alerts"]
        PUB["6. publish<br/>versioned snapshot + Parquet"]
    end

    subgraph WH["data/warehouse/cricket.duckdb  (WRITER ONLY)"]
        RAW[("raw<br/>match_json, ingest_log,<br/>people_registry")]
        STG[("staging<br/>flattened views")]
        CORE[("core<br/>star schema")]
        MART[("marts<br/>aggregates")]
        ENRS[("enrich<br/>player_attrs,<br/>match_candidates")]
        DQS[("dq / ops<br/>results, run log")]
    end

    subgraph SERVE["Serving (READ-ONLY consumers)"]
        SNAP[("data/serving/<br/>cricket_YYYYMMDDTHHMMSS.duckdb<br/>+ CURRENT pointer")]
        PQ[("data/exports/parquet/")]
        APP["Streamlit app<br/>7 pages + Review page"]
        NLQ["NL Q&A<br/>Ollama qwen2.5-coder<br/>-> guarded SELECT"]
        REVIEW[("data/review/decisions.sqlite<br/>intern review writes")]
    end

    CS_ALL --> ING
    CS_REC --> ING
    CS_REG --> ING
    ING --> RAW
    RAW --> DBT --> STG --> CORE --> MART
    WD --> ENR
    WP --> ENR
    CORE --> ENR --> ENRS --> DBT
    REVIEW -. "merged next run" .-> ENR
    MART --> DQ
    CORE --> DQ --> DQS
    DQ -->|pass| PUB
    DQ -->|fail| ALERT["Alert: log + Windows toast<br/>(+ optional webhook/email)"]
    PUB --> SNAP
    PUB --> PQ
    SNAP --> APP
    SNAP --> NLQ
    APP --> NLQ
    APP --> REVIEW
```

**How a run works:** ingest → `dbt build` (staging/core) → enrich → `dbt build` (enrichment-dependent models and marts) → DQ gate → publish.
If DQ fails, **nothing is published**, and the dashboard keeps serving the last good snapshot.

---

## 3. The DuckDB single-writer problem, and how this design solves it

DuckDB allows **either** one read-write process **or** many read-only processes on a file, never both at once.
On Windows, file locks are mandatory, so a Streamlit tab holding a read-only connection would make the nightly pipeline fail with a lock error.
"Just open the dashboard read-only" is therefore not enough.

**Solution: blue/green versioned snapshots.**

1. Only the pipeline opens `data/warehouse/cricket.duckdb`. Concurrent pipeline runs (scheduled + manual) are serialised by a `filelock` on `data/warehouse/.pipeline.lock`.
2. **Publish** creates a *new* file, `data/serving/cricket_<timestamp>.duckdb`. It does `ATTACH` and `CREATE TABLE AS` for `core.*` + `marts.*`, then `CHECKPOINT` and `DETACH`.
3. It then atomically rewrites the small `data/serving/CURRENT` text file (`os.replace`, with a short retry for Windows sharing violations).
4. Streamlit reads `CURRENT`, which is cached for about 60 s. It opens that snapshot with `read_only=True` and caches the connection *keyed by path*, so the new version is picked up automatically.
5. Cleanup keeps the newest N snapshots (default 3). Deleting an older one that is still open raises `PermissionError`, which is caught; the next run retries.

Result: the pipeline never waits for the dashboard, the dashboard never sees a half-built table, and rollback means editing `CURRENT`.
The snapshot is also a single file you can copy to an intern's laptop.

**Writes from the app** (interns approving fuzzy player matches) never touch DuckDB. They go to `data/review/decisions.sqlite`. SQLite in WAL mode handles a few concurrent small writers safely, and the next pipeline run merges these decisions in.

---

## 4. Tech choices and tradeoffs

| Layer | Choice | Why | Tradeoff / when to change |
|---|---|---|---|
| Storage/compute | **DuckDB** (one file) | Columnar, vectorised, native `read_json`, zero ops, ~15k matches / ~3.5M deliveries is tiny for it | Single writer (handled in §3). No auth or row-level security |
| Transform | **dbt-duckdb** | Lineage, tests, docs, and seeds for alias maps. The `external` materialization writes Parquet | Learning curve. JSON flattening is DuckDB-specific SQL, kept only in `staging` |
| Packaging | **uv** + `pyproject.toml` + lockfile | Fast and reproducible. CI uses the same lock | You could use pip + venv instead; I'll give both commands |
| CLI | **Typer** `cricket <cmd>` | One cross-platform entrypoint (Windows has no native `make`) | — |
| Orchestration | **Windows Task Scheduler → `cricket run-all`** | See §7 | Prefect if you outgrow it |
| Config | `config/settings.yaml` + `.env` via **pydantic-settings** | Typed, validated, env-overridable | — |
| Logging | stdlib `logging`, JSON lines, `RotatingFileHandler` → `logs/` | No dependency, greppable, tags every log line with its run_id | — |
| HTTP (enrichment) | `httpx` + `tenacity` (retries) + `hishel`/disk cache + token-bucket limiter | Polite and resumable, with no repeat calls | — |
| Fuzzy match | `rapidfuzz` | Fast, MIT-licensed | — |
| Dashboard | **Streamlit** + **Plotly** | Fastest path to multipage, filterable analytics | Not ideal for many concurrent users, which is fine for your team |
| NL → SQL | **Ollama** + `qwen2.5-coder:7b` (Q4) + **sqlglot** guardrails | Local, free. sqlglot parses and validates the AST before anything runs | 7B on CPU takes ~10–30 s per answer. On 8 GB RAM use `:3b` |
| Tests/CI | `pytest` + `dbt build` on fixture data, **GitHub Actions** | CI never downloads the full Cricsheet data | — |

### When PostgreSQL would be the better choice
- **Several processes must write concurrently.** For example, interns editing data in the app, or more than one pipeline.
- **A hosted, always-on app with auth.** Postgres gives roles, row-level security, and a network server.

**Migration path (cheap, by design):** keep DuckDB as the *transform engine* and make Postgres only the *serving store*.
The publish step changes from "CTAS into a new DuckDB file" to `ATTACH 'postgresql://…' AS pg (TYPE postgres)` + CTAS into `pg.marts.*`, using DuckDB's postgres extension.
dbt models, the dashboard SQL (ANSI-ish over marts), and the review queue (SQLite → a Postgres table) carry over with minimal change.
Alternatives worth knowing about: **MotherDuck** (hosted DuckDB, has a free tier) and **DuckLake** (a DuckDB lakehouse format with a multi-writer catalog).

---

## 5. Data layers (Medallion → DuckDB schemas)

| Schema | Built by | Contents | Materialization |
|---|---|---|---|
| `raw` | Python ingest | `raw.match_json` (match_id PK, file_name, source_zip, sha256, `payload JSON`, cricsheet `data_version`, `revision`, loaded_at, updated_at), `raw.ingest_log`, `raw.people_registry`, `raw.names_registry` | Tables, upsert by `match_id` when the hash changes |
| `staging` | dbt | 1:1 flattened: matches, teams, players-in-match, officials, innings, overs, deliveries, wickets, replacements, powerplays | Views (cheap, always fresh) |
| `intermediate` | dbt | Legal-ball logic, phase assignment, batter/bowler attribution, franchise and venue normalisation | Ephemeral/views |
| `core` | dbt | Star schema: `fact_delivery`, `fact_innings`, `fact_match`, `dim_player`, `dim_team`, `dim_venue`, `dim_season`, `dim_match`, `dim_date` | Tables (incremental on `fact_delivery` by `match_id`) |
| `marts` | dbt | Batting/bowling by season/phase/venue, matchups, team results, venue profiles, head-to-head | Tables + optional Parquet export |
| `enrich` | Python + dbt | Wikidata/Wikipedia attributes, match candidates with confidence | Tables |
| `dq`, `ops` | Python | DQ results history, pipeline run log | Tables |

---

## 6. Edge cases (how each will be modelled)

| Case | Cricsheet signal | Handling |
|---|---|---|
| Super over | `innings[].super_over = true` | `is_super_over` flag on facts; excluded from player aggregates by default; used to decide tied matches |
| DLS | `info.outcome.method = 'D/L'`; `innings[].target.{runs,overs}` | `is_dls`, `revised_target`, `revised_overs` on `fact_match`/`fact_innings` |
| No result / abandoned | `info.outcome.result = 'no result'`; may have zero innings | `result_type` ∈ {win, tie, no_result, draw}; matches with no innings kept in `dim_match`/`fact_match` |
| Tie | `outcome.result='tie'` + `outcome.eliminator` | `winner_team_key` from the eliminator; `decided_by_super_over` flag |
| Retired hurt / retired not out | `wickets[].kind = 'retired hurt'` / `'retired not out'` | Ends the innings but is **not a dismissal** (no bowler credit, not out for average) |
| Retired out | `kind = 'retired out'` | **Is a dismissal**, with no bowler credit |
| Bowler-credited wickets | kinds: bowled, caught, lbw, stumped, caught and bowled, hit wicket | `is_bowler_wicket` flag. Run out, obstructing, etc. are team-only dismissals |
| Non-striker dismissed | `wickets[].player_out ≠ batter` | Dismissal attributed to `player_out`, not the striker |
| Extras | `extras.{wides,noballs,byes,legbyes,penalty}` | Legal ball = no wide and no no-ball. Ball **faced** = not a wide. Bowler runs conceded = batter runs + wides + no-balls (not byes/leg-byes/penalty) |
| Impact player / concussion sub | `deliveries[].replacements.match[]` (`reason`) | `bridge_match_replacement`. `dim_player`-in-match role marks `is_impact_player` |
| Role replacements (runner/sub bowler finishing over) | `replacements.role[]` | Kept in staging. Bowler-of-record stays the one in `delivery.bowler` |
| Name variants | `info.registry.people` name → Cricsheet ID | **All joins use the registry ID**, never names. `dim_player.display_name` comes from `people.csv` `unique_name` |
| Team renames | e.g. Delhi Daredevils → Delhi Capitals, Kings XI Punjab → Punjab Kings | `seeds/team_aliases.csv` → `franchise_key` + `team_name_at_time` |
| Venue variants | e.g. "M Chinnaswamy Stadium" vs "M.Chinnaswamy Stadium, Bengaluru" | `seeds/venue_aliases.csv` + city. Unmapped venues are flagged by a dbt test (warn) |
| Phases | `innings[].powerplays[]` when present | PP from Cricsheet powerplay ranges. Otherwise `seeds/phase_rules.csv` (6-ball: 1–6 / 7–15 / 16–20; Hundred: balls 1–25 / 26–75 / 76–100). Rain-reduced innings scale death overs to the last ~25% of `target.overs` |
| Seasons | `info.season` as "2023" or "2007/08" | `dim_season` with `season_label`, `season_start_year` |

**Runs reconciliation (an honest caveat).** Cricsheet does **not** publish a separate scorecard total, so "sum of deliveries = innings total" can't be checked against an independent number. The checks are:
1. Per delivery: `runs.total = runs.batter + runs.extras`.
2. 2nd-innings `target.runs` = 1st-innings delivery sum + 1 (non-DLS matches).
3. Win margin "by runs" = run difference; "by wickets" = 10 − wickets lost (adjusted for retirements).
4. `fact_innings` = Σ `fact_delivery` (internal consistency between layers).

---

## 7. Orchestration: Windows Task Scheduler + Typer CLI (recommended)

**Why not Prefect (yet)?**
This is one daily batch job on one laptop. Prefect scheduling needs a long-running `prefect server` and worker/`serve()` process, which won't survive reboots or sleep unless you also service-ify it.
Task Scheduler is built in. It survives reboots, can "run as soon as possible after a missed start" (important on a laptop), and has a run history.
Retries, the file lock, the DQ gate, and alerting live in Python, so they are testable and portable to Linux cron or GitHub Actions unchanged.

**When to switch to Prefect:** multiple flows with dependencies across machines, a need for a UI showing run history/retries per task, or the move to a hosted setup.
The CLI commands map 1:1 onto Prefect tasks, so the migration is mostly adding decorators.

CLI surface (Phase 5 finalises it):
```
cricket ingest [--full]       # download + load raw (incremental by default)
cricket transform [--select]  # dbt build
cricket enrich [--limit N]    # Wikidata/Wikipedia + fuzzy match + review queue
cricket dq                    # data-quality gate
cricket publish               # snapshot + Parquet + CURRENT pointer
cricket run-all               # everything above, in order, under the file lock
cricket ask "question"        # NL -> SQL against the CURRENT snapshot
```

---

## 8. Repository structure

```
cricket_analytics/
├─ pyproject.toml              # deps + `cricket` console script (uv / pip)
├─ uv.lock
├─ .env.example                # secrets/overrides (webhook URL, contact for User-Agent)
├─ .gitignore                  # data/, logs/, .env, dbt target/
├─ README.md
├─ config/
│  └─ settings.yaml            # paths, URLs, scope filter, memory_limit, threads, LLM model, rate limits
├─ docs/
│  ├─ ARCHITECTURE.md          # this file
│  └─ ERD.md                   # Phase 2
├─ src/cricket/
│  ├─ __init__.py
│  ├─ cli.py                   # Typer entrypoint
│  ├─ config.py                # pydantic-settings loader
│  ├─ logging_setup.py         # JSON logs, run_id
│  ├─ db.py                    # writer connection, file lock, read-only snapshot resolver
│  ├─ ingest/
│  │  ├─ download.py           # conditional GET, ETag store, zip integrity check
│  │  ├─ load_raw.py           # hash diff, T20 filter, upsert into raw.match_json
│  │  ├─ registry.py           # people.csv / names.csv
│  │  └─ sql/raw_ddl.sql
│  ├─ enrich/
│  │  ├─ http.py               # rate limiter, retries, disk cache, User-Agent
│  │  ├─ wikidata.py           # SPARQL by ESPNcricinfo ID from people.csv
│  │  ├─ wikipedia.py          # infobox fallback (batting/bowling/role)
│  │  ├─ matcher.py            # rapidfuzz + confidence scoring
│  │  └─ review_queue.py       # SQLite decisions store
│  ├─ dq/
│  │  ├─ checks.py             # row counts, reconciliation, nulls, dupes, freshness
│  │  └─ alerts.py             # log, Windows toast, optional webhook/SMTP
│  ├─ publish/
│  │  └─ snapshot.py           # blue/green serving snapshot + Parquet export + cleanup
│  └─ nlq/
│     ├─ schema_context.py     # compact schema + column docs for the prompt
│     ├─ guardrails.py         # sqlglot: SELECT-only, allowlisted schemas, LIMIT, timeout
│     ├─ ollama_client.py
│     └─ examples.yaml         # few-shot question→SQL pairs
├─ dbt/
│  ├─ dbt_project.yml
│  ├─ profiles.yml             # points at data/warehouse/cricket.duckdb
│  ├─ packages.yml             # dbt_utils
│  ├─ seeds/                   # team_aliases.csv, venue_aliases.csv, phase_rules.csv, dismissal_kinds.csv
│  ├─ macros/
│  ├─ models/
│  │  ├─ staging/
│  │  ├─ intermediate/
│  │  ├─ core/
│  │  └─ marts/
│  └─ tests/                   # singular tests (runs reconciliation etc.)
├─ app/
│  ├─ Home.py                  # Overview
│  ├─ pages/                   # 1_Player_Profile.py … 6_Season_Trends.py, 7_Ask.py, 8_Review.py
│  ├─ lib/                     # data_access.py (read-only snapshot), filters.py, charts.py
│  └─ .streamlit/config.toml
├─ tests/
│  ├─ fixtures/                # hand-made Cricsheet JSONs: super over, DLS, no result, retired hurt, impact player
│  └─ test_*.py
├─ scripts/
│  └─ register_task.ps1        # creates the Windows scheduled task
├─ .github/workflows/ci.yml
├─ data/                       # git-ignored
│  ├─ raw/zips/  raw/registry/  raw/extracted/
│  ├─ warehouse/cricket.duckdb
│  ├─ serving/ (snapshots + CURRENT)
│  ├─ exports/parquet/
│  ├─ cache/http/
│  └─ review/decisions.sqlite
└─ logs/
```

---

## 9. Risks (flagged honestly)

**Performance**
- Initial load: ~23k files scanned, 8.5k skipped by a byte-level pre-filter, 14.7k loaded. **Measured: ~9 min** on this laptop, one-off. A no-change re-run takes ~3 s.
- Loading thousands of small JSON files: T20 files are ~50–150 KB, well under DuckDB's 16 MB `maximum_object_size`. The real cost is per-file overhead, so load in batches (one `read_json` over a file list per batch, one transaction per batch), not one transaction per file.
- The 7B LLM on CPU is the slowest part (~10–30 s per answer). Cache answers per (question, snapshot).
- Set DuckDB `memory_limit` to ~50% of RAM (default config: 6 GB on the assumed 16 GB machine) and `threads` to the number of physical cores.

**Storage (estimates, to be measured in Phase 1)**
- Zips: `all_json.zip` is 149 MB (measured). The last 3 versions of each zip are kept (~450 MB worst case).
- Warehouse: raw JSON is 1.21 GB as published (pretty-printed) and 0.53 GB minified. The verbatim version produced a 2.2 GB file, so RAW stores it minified by default (`ingest.minify_payload`). Core + marts will be a few hundred MB more.
- Snapshots: ~100–300 MB each, ×3 retained.

**Legal**
- **Cricsheet (ODC-BY):** attribution and a licence link are required on any public or shared output (dashboard footer, exported files' README).
- **Wikidata:** CC0, no restriction. **Wikipedia:** CC BY-SA. Facts like DOB aren't copyrightable, but keep source URLs per attribute and credit Wikipedia.
- **Wikimedia API etiquette:** send a descriptive User-Agent with *your* contact (set in `.env`; I won't hardcode it), use `maxlag`, and keep ≤1 request/s for HTML-ish endpoints.
- **Cricsheet withholds every match involving Afghanistan** (and the Afghanistan Premier League), see cricsheet.org/downloads. Afghan players appear only through franchise and invitational games, so their career totals are incomplete. Every figure that compares countries leaves Afghanistan out.
- **ESPNcricinfo / Cricbuzz HTML scraping: not planned.** Their terms prohibit automated scraping. The design gets their IDs from Cricsheet's register *as join keys only*.
- **Personal data:** DOBs of public sportspeople are low-risk but still personal data. Keep them local, and don't publish an enriched player export publicly without a reason.
- **Data gaps:** withheld Afghanistan matches (see above), and older seasons with incomplete coverage. Label coverage on the Overview page so no one draws wrong conclusions.

---

## 10. Next phase
**Phase 1: ingestion code + DDL.** It covers `pyproject.toml`, config, logging, the downloader (conditional GET), the hash-based idempotent loader with the T20 filter, the registry loader, `raw` DDL, pytest fixtures, run/test steps and pitfalls.
