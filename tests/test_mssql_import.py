"""SQL Server import: types, lineage, idempotent replace, failure safety, connection string.
Uses a fake pyodbc connection, so no server or driver is needed."""

from __future__ import annotations

import datetime as dt

import duckdb
import pytest

from cricket.config import Settings
from cricket.ingest import mssql

PLAYERS = {
    "types": [("Player_Id", "int"), ("Player_Name", "varchar"), ("DOB", "date"), ("Full Name", "varchar")],
    # the legacy ODBC driver hands DATE back as a string
    "rows": [(1, "SC Ganguly", "1972-07-08", "Sourav Chandidas Ganguly"), (8, "V Kohli", "not a date", None)],
}


class FakeCursor:
    def __init__(self, tables):
        self.tables, self.description, self._rows = tables, None, []

    def execute(self, sql, *params):
        if "INFORMATION_SCHEMA" in sql:
            spec = self.tables.get(params[0])
            self._rows = spec["types"] if spec else []
        else:
            name = sql.split("[", 1)[1].rstrip("]")
            spec = self.tables[name]
            self.description = [(c, None) for c, _ in spec["types"]]
            self._rows = spec["rows"]
        return self

    def fetchall(self):
        return list(self._rows)


class FakeConn:
    def __init__(self, tables):
        self.tables = tables

    def cursor(self):
        return FakeCursor(self.tables)

    def close(self):
        pass


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(paths={"warehouse": tmp_path / "wh.duckdb", "logs_dir": tmp_path / "logs"},
                    mssql={"server": "SRV", "database": "IPL", "user": "u", "password": "p",
                           "tables": ["Dim_Player_Master_2022"]})


def _q(settings, sql):
    with duckdb.connect(str(settings.path(settings.paths.warehouse)), read_only=True) as con:
        return con.execute(sql).fetchall()


def test_import_casts_types_and_adds_lineage(settings):
    out = mssql.run_mssql_import(settings, "r1", src_con=FakeConn({"Dim_Player_Master_2022": PLAYERS}))
    assert out["tables"] == {"raw_mssql.dim_player_master_2022": 2}
    types = dict(_q(settings, "SELECT column_name, data_type FROM duckdb_columns() "
                              "WHERE table_name = 'dim_player_master_2022'"))
    assert types["DOB"] == "DATE" and types["Player_Id"] == "INTEGER" and types["Full Name"] == "VARCHAR"
    rows = _q(settings, 'SELECT Player_Name, DOB, _source FROM raw_mssql.dim_player_master_2022 ORDER BY 1')
    assert rows[0] == ("SC Ganguly", dt.date(1972, 7, 8), "SRV/IPL.dbo.Dim_Player_Master_2022")
    assert rows[1][1] is None  # a bad value becomes NULL instead of failing the import
    assert _q(settings, "SELECT status FROM ops.pipeline_run WHERE run_id = 'r1'") == [("success",)]


def test_reimport_replaces_snapshot(settings):
    fake = {"Dim_Player_Master_2022": PLAYERS}
    mssql.run_mssql_import(settings, "r1", src_con=FakeConn(fake))
    fewer = {"Dim_Player_Master_2022": {**PLAYERS, "rows": PLAYERS["rows"][:1]}}
    mssql.run_mssql_import(settings, "r2", src_con=FakeConn(fewer))
    assert _q(settings, "SELECT count(*) FROM raw_mssql.dim_player_master_2022") == [(1,)]


def test_missing_table_fails_before_touching_warehouse(settings):
    mssql.run_mssql_import(settings, "r1", src_con=FakeConn({"Dim_Player_Master_2022": PLAYERS}))
    with pytest.raises(mssql.MssqlImportError, match="not found"):
        mssql.run_mssql_import(settings, "r2", tables=["Dim_Player_Master_2022", "Nope"],
                               src_con=FakeConn({"Dim_Player_Master_2022": PLAYERS}))
    assert _q(settings, "SELECT count(*) FROM raw_mssql.dim_player_master_2022") == [(2,)]


def test_rejects_odd_table_names(settings):
    with pytest.raises(mssql.MssqlImportError, match="unusual"):
        mssql.run_mssql_import(settings, "r", tables=["x]; DROP TABLE y; --"], src_con=FakeConn({}))


def test_connection_string_escapes_password(settings):
    settings.mssql.password = type(settings.mssql.password)("ab;c}#7")
    cs = mssql.connection_string(settings)
    assert "PWD={ab;c}}#7}" in cs and "UID=u" in cs and "DRIVER={SQL Server}" in cs


def test_connection_string_requires_credentials(tmp_path):
    s = Settings(mssql={"server": "SRV", "database": "IPL"})
    with pytest.raises(mssql.MssqlImportError, match="PASSWORD"):
        mssql.connection_string(s)
    s.mssql.trusted_connection = True
    assert "Trusted_Connection=yes" in mssql.connection_string(s)


def test_password_never_in_settings_repr(settings):
    assert "p" not in repr(settings.mssql.password).replace("SecretStr", "")
    assert mssql.target_name("Dim_Player__Match_Updated_2008_2022") == "dim_player_match_updated_2008_2022"
