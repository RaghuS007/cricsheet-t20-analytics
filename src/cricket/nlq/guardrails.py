"""SQL guardrails for LLM-generated queries: allowlist, not blocklist.

A query is accepted only if ALL of these hold:
  1. it parses (DuckDB dialect) as exactly ONE statement;
  2. that statement is a query (SELECT / UNION / INTERSECT / EXCEPT, CTEs allowed);
  3. no node anywhere in the tree is a write/DDL/session/IO statement (catches DML in CTEs);
  4. every table it reads is on the allowlist (or a CTE it defines); no table functions,
     no `FROM 'file.parquet'`;
  5. it calls no IO, environment or system functions (read_*, glob, getenv, pragma_*, ...).
It is then rewritten with schema-qualified tables and a forced LIMIT.

Defence in depth: execution also uses a read-only connection with external access disabled and
configuration locked (cricket.publish.snapshot.connect_readonly), plus a timeout. Even a
guardrail bug can't write data or read files.
"""

from __future__ import annotations

import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

_FORBIDDEN_NODES = tuple(getattr(exp, n) for n in (
    "Insert", "Update", "Delete", "Create", "Drop", "Alter", "Command", "Merge", "Copy", "Set",
    "Pragma", "Attach", "Detach", "Use", "Transaction", "Commit", "Rollback", "LoadData",
    "Describe", "Export", "Install", "Summarize", "Refresh", "Cache", "Uncache", "TruncateTable",
    "Kill", "Grant", "Revoke", "ReadCSV", "ReadParquet",
) if hasattr(exp, n))

_FORBIDDEN_FUNC = re.compile(
    r"^(read_\w*|glob|getenv|sniff_csv|query|query_table|parquet_\w*|iceberg_\w*|delta_\w*|"
    r"pragma_\w*|duckdb_\w*|which_secret|load|install|current_setting|set_\w*|"
    r"system|shell|http\w*|s3\w*|sqlite_\w*|postgres_\w*|mysql_\w*|json_execute_serialized_sql)$",
    re.IGNORECASE,
)


class UnsafeSqlError(ValueError):
    """The generated SQL was rejected; the message is fed back to the LLM for one repair try."""


def validate_sql(sql: str, allowed_tables: dict[str, str], *, max_rows: int) -> str:
    """allowed_tables: table name -> schema, e.g. {"mart_batting_innings": "marts"}.
    Returns safe, normalised SQL or raises UnsafeSqlError."""
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise UnsafeSqlError("empty query")
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except ParseError as exc:
        raise UnsafeSqlError(f"could not parse SQL: {str(exc).splitlines()[0]}") from exc
    if len(statements) != 1:
        raise UnsafeSqlError("exactly one statement is allowed")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise UnsafeSqlError(f"only SELECT queries are allowed, got {type(tree).__name__}")

    for node in tree.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise UnsafeSqlError(f"forbidden operation: {type(node).__name__}")
        if isinstance(node, exp.Func):
            name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
            if _FORBIDDEN_FUNC.match(name or ""):
                raise UnsafeSqlError(f"function not allowed: {name}")

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    schema_of = {k.lower(): v for k, v in allowed_tables.items()}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise UnsafeSqlError("table functions / file paths are not allowed in FROM")
        name, db, catalog = table.name.lower(), (table.db or "").lower(), table.catalog
        if catalog:
            raise UnsafeSqlError("catalog-qualified names are not allowed")
        if not db and name in cte_names:
            continue
        if name not in schema_of or (db and db != schema_of[name].lower()):
            raise UnsafeSqlError(f"table not allowed: {(db + '.') if db else ''}{name}. "
                                 f"Use one of: {', '.join(sorted(allowed_tables))}")
        if not db:
            table.set("db", exp.to_identifier(schema_of[name]))

    limit = tree.args.get("limit")
    current = None
    if isinstance(limit, exp.Limit) and isinstance(limit.expression, exp.Literal) and limit.expression.is_int:
        current = int(limit.expression.this)
    if isinstance(tree, exp.Select):
        if current is None or current > max_rows:
            tree = tree.limit(max_rows)
    elif current is None or current > max_rows:  # UNION etc.: wrap
        tree = exp.select("*").from_(tree.subquery("q")).limit(max_rows)
    return tree.sql(dialect="duckdb")


def extract_sql(text: str) -> str:
    """Pull the SQL out of an LLM reply (```sql fenced block preferred)."""
    m = re.search(r"```(?:sql|duckdb)?\s*(.*?)```", text, re.S | re.I)
    return (m.group(1) if m else text).strip()
