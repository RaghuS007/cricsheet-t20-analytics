import pytest
from pydantic import ValidationError

from cricket.config import DuckDBCfg, Settings


def test_env_override(monkeypatch):
    monkeypatch.setenv("CRICKET_DUCKDB__THREADS", "3")
    assert Settings().duckdb.threads == 3


def test_memory_limit_is_validated():
    with pytest.raises(ValidationError):
        DuckDBCfg(memory_limit="6GB'; DROP TABLE x; --")


def test_default_scope_is_t20():
    assert Settings().cricsheet.match_types == ["T20", "IT20"]
