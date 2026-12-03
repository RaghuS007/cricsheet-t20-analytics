import pytest
import yaml
from pydantic import ValidationError

from cricket.config import PROJECT_ROOT, DuckDBCfg, Settings


def test_env_override(monkeypatch):
    monkeypatch.setenv("CRICKET_DUCKDB__THREADS", "3")
    assert Settings().duckdb.threads == 3


def test_memory_limit_is_validated():
    with pytest.raises(ValidationError):
        DuckDBCfg(memory_limit="6GB'; DROP TABLE x; --")


def test_scope_is_t20_one_day_and_multi_day():
    assert Settings().cricsheet.match_types == ["T20", "IT20", "ODI", "ODM", "Test", "MDM"]


def test_dbt_scope_matches_settings():
    """Ingest (settings.yaml) and dbt (dbt_project.yml vars) must agree on the match types."""
    dbt_project = yaml.safe_load((PROJECT_ROOT / "dbt" / "dbt_project.yml").read_text(encoding="utf-8"))
    assert dbt_project["vars"]["match_types"] == Settings().cricsheet.match_types
