-- ENRICH layer: written by `cricket enrich`, read by dbt (dim_player).
-- Created empty up-front so dbt can build even before the first enrichment run.

CREATE SCHEMA IF NOT EXISTS enrich;

-- Which Wikidata item each Cricsheet player is, and how we know.
CREATE TABLE IF NOT EXISTS enrich.player_identity (
    player_key      VARCHAR PRIMARY KEY,
    wikidata_qid    VARCHAR NOT NULL,
    match_method    VARCHAR NOT NULL,   -- cricinfo_id | cricketarchive_id | fuzzy_auto | manual
    confidence      DOUBLE  NOT NULL,   -- 1.0 for ID joins / manual; fuzzy score otherwise
    evidence        JSON,
    matched_at      TIMESTAMP NOT NULL,
    run_id          VARCHAR NOT NULL
);

-- Wikidata facts (CC0), raw labels + normalised values.
CREATE TABLE IF NOT EXISTS enrich.wikidata_person (
    wikidata_qid        VARCHAR PRIMARY KEY,
    label               VARCHAR,
    dob                 DATE,
    dob_precision       INTEGER,            -- 11 = day, 10 = month, 9 = year
    dob_conflict        BOOLEAN,
    gender              VARCHAR,
    citizenships        VARCHAR[],
    sport_countries     VARCHAR[],          -- P1532 "country for sport"
    bowling_styles_raw  VARCHAR[],
    playing_hands_raw   VARCHAR[],
    positions_raw       VARCHAR[],
    cricinfo_ids        VARCHAR[],
    is_cricketer        BOOLEAN,
    enwiki_title        VARCHAR,
    batting_hand        VARCHAR,
    bowling_arm         VARCHAR,
    bowling_type        VARCHAR,
    bowling_style       VARCHAR,
    playing_role        VARCHAR,
    playing_role_detail VARCHAR,
    retrieved_at        TIMESTAMP NOT NULL
);

-- {{Infobox cricketer}} fields from English Wikipedia (CC BY-SA; keep source_url for attribution).
CREATE TABLE IF NOT EXISTS enrich.wikipedia_infobox (
    enwiki_title        VARCHAR PRIMARY KEY,
    revid               BIGINT,
    source_url          VARCHAR,
    batting_raw         VARCHAR,
    bowling_raw         VARCHAR,
    role_raw            VARCHAR,
    country_raw         VARCHAR,
    birth_date          DATE,
    batting_hand        VARCHAR,
    bowling_arm         VARCHAR,
    bowling_type        VARCHAR,
    bowling_style       VARCHAR,
    playing_role        VARCHAR,
    playing_role_detail VARCHAR,
    retrieved_at        TIMESTAMP NOT NULL
);

-- Every fuzzy candidate scored in the latest run (audit trail for the review queue).
CREATE TABLE IF NOT EXISTS enrich.match_candidates (
    player_key      VARCHAR NOT NULL,
    wikidata_qid    VARCHAR NOT NULL,
    candidate_label VARCHAR,
    score           DOUBLE,
    decision        VARCHAR,    -- auto | review | reject
    evidence        JSON,
    run_id          VARCHAR NOT NULL,
    created_at      TIMESTAMP NOT NULL
);
