"""Copy tables from a SQL Server database into the DuckDB warehouse (schema raw_mssql).

Used for the team's IPL reference data on BI-CLIENT (player master, player-match roles,
captains/keepers). Each import is a full snapshot: every table is replaced inside one
transaction, so a failed import leaves the previous copy intact, and re-running is idempotent.

Raw means raw: source column names and values are kept as they are; cleaning and mapping to
Cricsheet players happen in dbt staging. Every copied table gets two lineage columns:
_source ("server/database.dbo.table") and _loaded_at (UTC).

Credentials come from settings (CRICKET_MSSQL__* in .env); they are never logged.
"""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import pandas as pd

from cricket.config import Settings
from cricket.db import finish_run, start_run, utcnow, writer_connection

log = logging.getLogger(__name__)

_IDENT = re.compile(r"^[A-Za-z0-9_ \-]{1,128}$")


class MssqlImportError(RuntimeError):
    pass


def target_name(source_table: str) -> str:
    """'Dim_Player__Match_Updated_2008_2022' -> 'dim_player_match_updated_2008_2022'."""
    return re.sub(r"[^0-9a-z]+", "_", source_table.lower()).strip("_")


def connection_string(settings: Settings) -> str:
    m = settings.mssql
    if not m.server or not m.database:
        raise MssqlImportError("Set CRICKET_MSSQL__SERVER and CRICKET_MSSQL__DATABASE in .env.")
    parts = [f"DRIVER={{{m.driver}}}", f"SERVER={m.server}", f"DATABASE={m.database}"]
    if m.trusted_connection:
        parts.append("Trusted_Connection=yes")
    else:
        if not m.user or m.password is None:
            raise MssqlImportError("Set CRICKET_MSSQL__USER and CRICKET_MSSQL__PASSWORD in .env "
                                   "(or CRICKET_MSSQL__TRUSTED_CONNECTION=true for Windows auth).")
        pwd = m.password.get_secret_value().replace("}", "}}")
        parts += [f"UID={m.user}", f"PWD={{{pwd}}}"]   # braces: passwords may contain ; or #
    return ";".join(parts)


def connect(settings: Settings):  # -> pyodbc.Connection
    try:
        import pyodbc
    except ImportError as exc:
        raise MssqlImportError('pyodbc is not installed: pip install -e ".[mssql]"') from exc
    try:
        con = pyodbc.connect(connection_string(settings), timeout=settings.mssql.timeout_s, readonly=True)
    except pyodbc.Error as exc:
        # The message never contains the password, but keep it short and actionable.
        raise MssqlImportError(f"Could not connect to {settings.mssql.server}/{settings.mssql.database}: "
                               f"{exc.args[-1] if exc.args else exc}") from exc
    return con


# SQL Server type -> DuckDB type, applied on load. The legacy "SQL Server" ODBC driver returns
# DATE/TIME/DATETIME2 as strings, so types are taken from the catalog, not from the driver.
_TYPE_MAP = {
    "date": "DATE", "datetime": "TIMESTAMP", "datetime2": "TIMESTAMP", "smalldatetime": "TIMESTAMP",
    "time": "TIME", "bit": "BOOLEAN", "tinyint": "SMALLINT", "smallint": "SMALLINT", "int": "INTEGER",
    "bigint": "BIGINT", "real": "FLOAT", "float": "DOUBLE", "decimal": "DOUBLE", "numeric": "DOUBLE",
    "money": "DOUBLE", "smallmoney": "DOUBLE",
}


def fetch_table(src_con, table: str) -> tuple[pd.DataFrame, dict[str, str]]:
    """Rows of dbo.<table>, plus {column: SQL Server data type} from INFORMATION_SCHEMA."""
    if not _IDENT.match(table):
        raise MssqlImportError(f"Refusing unusual table name {table!r}")
    cur = src_con.cursor()
    types = {r[0]: r[1].lower() for r in cur.execute(
        "SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ?", table).fetchall()}
    if not types:
        raise MssqlImportError(f"Table dbo.{table} not found (or no permission)")
    cur.execute(f"SELECT * FROM dbo.[{table}]")
    cols = [d[0] for d in cur.description]
    return pd.DataFrame.from_records([tuple(r) for r in cur.fetchall()], columns=cols), types


def _select_list(df: pd.DataFrame, types: dict[str, str]) -> str:
    """Columns cast to their source types (TRY_CAST: a bad value becomes NULL, not a failed import)."""
    out = []
    for col in df.columns:
        q = '"' + col.replace('"', '""') + '"'
        duck = _TYPE_MAP.get(types.get(col, ""))
        out.append(f"TRY_CAST({q} AS {duck}) AS {q}" if duck else q)
    return ", ".join(out)


def run_mssql_import(settings: Settings, run_id: str, tables: list[str] | None = None,
                     src_con: Any = None) -> dict[str, Any]:
    """Copy each configured table into <target_schema>. `src_con` is injectable for tests."""
    m = settings.mssql
    tables = tables or m.tables
    if not tables:
        raise MssqlImportError("No tables configured (mssql.tables in config/settings.yaml).")
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", m.target_schema):
        raise MssqlImportError(f"Invalid target schema {m.target_schema!r}")

    own = src_con is None
    src_con = src_con or connect(settings)
    source = f"{m.server}/{m.database}"
    frames: dict[str, tuple[pd.DataFrame, dict[str, str]]] = {}
    try:
        for t in tables:            # read everything first: no write lock held during the network part
            t0 = time.monotonic()
            frames[t] = fetch_table(src_con, t)
            log.info("read %s.dbo.%s: %d rows, %d cols (%.1fs)", source, t, len(frames[t][0]),
                     frames[t][0].shape[1], time.monotonic() - t0)
    finally:
        if own:
            src_con.close()

    loaded_at = utcnow()
    summary: dict[str, Any] = {"run_id": run_id, "source": source, "schema": m.target_schema, "tables": {}}
    with writer_connection(settings) as con:
        start_run(con, run_id, "import-sqlserver")
        try:
            con.execute("BEGIN")
            con.execute(f"CREATE SCHEMA IF NOT EXISTS {m.target_schema}")
            for t, (df, types) in frames.items():
                name = f"{m.target_schema}.{target_name(t)}"
                con.register("_mssql_df", df)
                con.execute(f"CREATE OR REPLACE TABLE {name} AS SELECT {_select_list(df, types)}, "
                            f"? AS _source, ? AS _loaded_at FROM _mssql_df",
                            [f"{source}.dbo.{t}", loaded_at])
                con.unregister("_mssql_df")
                summary["tables"][name] = len(df)
            con.execute("COMMIT")
        except Exception as exc:
            con.execute("ROLLBACK")
            finish_run(con, run_id, "failed", {"error": repr(exc)})
            raise
        finish_run(con, run_id, "success", summary)
    for name, n in summary["tables"].items():
        log.info("loaded %s (%d rows)", name, n)
    return summary
