"""Load the Cricsheet people register (people.csv, names.csv) into RAW.

people.csv maps each Cricsheet person `identifier` (the ID used in info.registry.people of every
match) to external IDs: key_cricinfo, key_cricketarchive, key_bcci, ... Phase 3 joins Wikidata via
key_cricinfo. names.csv lists alternative spellings per identifier.

Each load is a full replace inside a transaction, so a bad file never replaces a good table.
All columns are loaded as VARCHAR: IDs must never be coerced to numbers (leading zeros, overflow),
and new key_* columns that Cricsheet adds flow through automatically.
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb

from cricket.db import utcnow

log = logging.getLogger(__name__)

# table name -> required columns. The allowlist also guards the f-string table name below.
REGISTRY_TABLES: dict[str, set[str]] = {
    "people_registry": {"identifier", "name", "unique_name"},
    "names_registry": {"identifier", "name"},
}


class RegistryValidationError(ValueError):
    pass


def table_exists(con: duckdb.DuckDBPyConnection, schema: str, table: str) -> bool:
    return bool(
        con.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema = ? AND table_name = ?",
            [schema, table],
        ).fetchone()[0]
    )


def load_registry_csv(
    con: duckdb.DuckDBPyConnection, csv_path: Path, table: str, *, source_sha256: str
) -> int:
    if table not in REGISTRY_TABLES:
        raise ValueError(f"unknown registry table {table!r}")
    required = REGISTRY_TABLES[table]

    con.execute("BEGIN TRANSACTION")
    try:
        con.execute(
            f"""
            CREATE OR REPLACE TABLE raw.{table} AS
            SELECT *, $file AS source_file, $sha AS source_sha256, $ts AS loaded_at
            FROM read_csv($path, header = true, all_varchar = true)
            """,
            {"file": csv_path.name, "sha": source_sha256, "ts": utcnow(),
             "path": csv_path.as_posix()},
        )
        cols = {r[0] for r in con.execute(f"DESCRIBE raw.{table}").fetchall()}
        if missing := required - cols:
            raise RegistryValidationError(f"{csv_path.name}: missing columns {sorted(missing)}")

        n, n_null = con.execute(
            f"SELECT count(*), count(*) FILTER (WHERE identifier IS NULL) FROM raw.{table}"
        ).fetchone()
        if n == 0:
            raise RegistryValidationError(f"{csv_path.name}: no rows")
        if n_null:
            raise RegistryValidationError(f"{csv_path.name}: {n_null} rows with NULL identifier")
        if table == "people_registry":
            dupes = con.execute(
                "SELECT count(*) - count(DISTINCT identifier) FROM raw.people_registry"
            ).fetchone()[0]
            if dupes:
                raise RegistryValidationError(f"{csv_path.name}: {dupes} duplicate identifiers")
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    log.info("loaded raw.%s: %d rows from %s", table, n, csv_path.name)
    return int(n)
