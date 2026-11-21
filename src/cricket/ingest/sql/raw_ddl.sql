-- RAW layer + operational metadata.
-- Idempotent: every statement is IF NOT EXISTS, applied on every writer connection.
-- All timestamps are UTC (naive TIMESTAMP, written by Python).

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS ops;

-- One row per in-scope Cricsheet match, latest version only.
-- payload holds the original document; staging (dbt, Phase 2) flattens it.
CREATE TABLE IF NOT EXISTS raw.match_json (
    match_id                VARCHAR   PRIMARY KEY,  -- Cricsheet file stem, e.g. '1082591'
    file_name               VARCHAR   NOT NULL,     -- member name inside the zip
    source_zip              VARCHAR   NOT NULL,     -- local zip file it was last loaded from
    sha256                  VARCHAR   NOT NULL,     -- hash of the original file bytes
    payload                 JSON      NOT NULL,     -- full original JSON document
    match_type              VARCHAR   NOT NULL,     -- info.match_type (T20 / IT20)
    gender                  VARCHAR,                -- info.gender
    match_start_date        DATE,                   -- info.dates[0]
    data_version            VARCHAR,                -- meta.data_version
    revision                INTEGER,                -- meta.revision (Cricsheet bumps on corrections)
    first_loaded_at         TIMESTAMP NOT NULL,
    updated_at              TIMESTAMP NOT NULL,
    load_run_id             VARCHAR   NOT NULL,
    load_count              INTEGER   NOT NULL DEFAULT 1,  -- versions seen (1 = never changed)
    removed_from_source_at  TIMESTAMP              -- set when a full scan no longer contains it
);

-- Previous versions of matches that Cricsheet later corrected (audit / reproducibility).
CREATE TABLE IF NOT EXISTS raw.match_json_history (
    match_id                VARCHAR   NOT NULL,
    sha256                  VARCHAR   NOT NULL,
    payload                 JSON      NOT NULL,
    revision                INTEGER,
    source_zip              VARCHAR,
    superseded_at           TIMESTAMP NOT NULL,
    superseded_by_sha256    VARCHAR   NOT NULL,
    superseded_by_run_id    VARCHAR   NOT NULL
);

-- Every zip member ever seen, in scope or not. This ledger makes re-runs cheap:
-- unchanged files (same CRC32 + size, or same sha256) are skipped without re-parsing,
-- and out-of-scope formats (ODI/Test...) are never extracted twice.
CREATE TABLE IF NOT EXISTS raw.ingest_manifest (
    match_id                VARCHAR   PRIMARY KEY,
    sha256                  VARCHAR   NOT NULL,
    member_crc32            BIGINT    NOT NULL,
    member_size             BIGINT    NOT NULL,
    match_type              VARCHAR,
    gender                  VARCHAR,
    status                  VARCHAR   NOT NULL,     -- included | out_of_scope | invalid_json
    source_zip              VARCHAR   NOT NULL,
    first_seen_at           TIMESTAMP NOT NULL,
    last_changed_at         TIMESTAMP NOT NULL
);

-- Every download attempt (zips and registry CSVs).
CREATE TABLE IF NOT EXISTS raw.download_log (
    run_id                  VARCHAR   NOT NULL,
    url                     VARCHAR   NOT NULL,
    status                  VARCHAR   NOT NULL,     -- downloaded | not_modified | unchanged | failed
    http_status             INTEGER,
    local_path              VARCHAR,
    etag                    VARCHAR,
    last_modified           VARCHAR,
    sha256                  VARCHAR,
    bytes                   BIGINT,
    started_at              TIMESTAMP NOT NULL,
    finished_at             TIMESTAMP,
    loaded_at               TIMESTAMP,              -- contents successfully loaded into raw
    error                   VARCHAR,
    PRIMARY KEY (run_id, url)
);

-- One row per CLI invocation.
CREATE TABLE IF NOT EXISTS ops.pipeline_run (
    run_id                  VARCHAR   PRIMARY KEY,
    command                 VARCHAR   NOT NULL,
    started_at              TIMESTAMP NOT NULL,
    finished_at             TIMESTAMP,
    status                  VARCHAR   NOT NULL,     -- running | success | failed
    details                 JSON
);

-- raw.people_registry and raw.names_registry are created by registry.py with
-- CREATE OR REPLACE ... AS SELECT * FROM read_csv(...), so new identifier columns
-- that Cricsheet adds (key_xxx) flow through without a DDL change.

-- Data-quality results history (one row per check per `cricket dq` run).
CREATE TABLE IF NOT EXISTS ops.dq_results (
    run_id      VARCHAR   NOT NULL,
    check_name  VARCHAR   NOT NULL,
    severity    VARCHAR   NOT NULL,     -- error | warn | info
    passed      BOOLEAN   NOT NULL,
    observed    DOUBLE,
    threshold   DOUBLE,
    detail      VARCHAR,
    checked_at  TIMESTAMP NOT NULL
);
