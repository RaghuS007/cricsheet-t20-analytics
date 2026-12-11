"""Typed configuration.

Precedence (highest first): explicit kwargs > environment (CRICKET_*) > .env > config/settings.yaml
> defaults below. Relative paths resolve against the project root, so the pipeline behaves the
same whether it is launched from a terminal, Task Scheduler, or CI.
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)


def _find_project_root() -> Path:
    """CRICKET_HOME wins; otherwise walk up from this file to the folder holding pyproject.toml."""
    env_home = os.environ.get("CRICKET_HOME")
    if env_home:
        return Path(env_home).resolve()
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").exists() and (parent / "config").is_dir():
            return parent
    return Path.cwd().resolve()


PROJECT_ROOT = _find_project_root()


def _config_file() -> Path:
    return Path(os.environ.get("CRICKET_CONFIG", PROJECT_ROOT / "config" / "settings.yaml"))


class PathsCfg(BaseModel):
    raw_zip_dir: Path = Path("data/raw/zips")
    extract_dir: Path = Path("data/raw/extracted")
    registry_dir: Path = Path("data/raw/registry")
    warehouse: Path = Path("data/warehouse/cricket.duckdb")
    serving_dir: Path = Path("data/serving")
    logs_dir: Path = Path("logs")


_MEM_RE = re.compile(r"^\d+(\.\d+)?\s*(KB|MB|GB|TB|KiB|MiB|GiB|TiB)$", re.IGNORECASE)


class DuckDBCfg(BaseModel):
    memory_limit: str = "6GB"
    threads: int = Field(default=4, ge=1, le=256)
    lock_timeout_s: float = Field(default=60, ge=0)

    @field_validator("memory_limit")
    @classmethod
    def _check_mem(cls, v: str) -> str:
        # Validated because it is interpolated into a SET statement (SET takes no parameters).
        if not _MEM_RE.match(v.strip()):
            raise ValueError(f"memory_limit must look like '6GB' or '512MB', got {v!r}")
        return v.strip()


class HttpCfg(BaseModel):
    user_agent: str = "cricket-analytics-pipeline/0.1 (personal, non-commercial research)"
    timeout_s: float = 120
    max_retries: int = Field(default=4, ge=1)


class CricsheetCfg(BaseModel):
    base_url: str = "https://cricsheet.org"
    full_zip: str = "/downloads/all_json.zip"
    incremental_zip: str = "/downloads/recently_added_7_json.zip"
    people_csv: str = "/register/people.csv"
    names_csv: str = "/register/names.csv"
    full_refresh_days: int = Field(default=7, ge=1)
    match_types: list[str] = Field(default_factory=lambda: ["T20", "IT20"])
    keep_zip_versions: int = Field(default=3, ge=1)

    def url(self, path: str) -> str:
        return self.base_url.rstrip("/") + "/" + path.lstrip("/")


class IngestCfg(BaseModel):
    batch_size: int = Field(default=1000, ge=1)
    keep_extracted: bool = False
    minify_payload: bool = True
    min_full_scan_ratio: float = Field(default=0.9, ge=0, le=1)


class EnrichCfg(BaseModel):
    cache_path: Path = Path("data/cache/http/cache.sqlite")
    review_db: Path = Path("data/review/decisions.sqlite")
    cache_ttl_days: float = Field(default=30, ge=0)
    wikidata_sparql_url: str = "https://query.wikidata.org/sparql"
    wikidata_api_url: str = "https://www.wikidata.org/w/api.php"
    wikipedia_api_url: str = "https://en.wikipedia.org/w/api.php"
    # Minimum seconds between requests to each host (requests are always serial).
    min_interval_s: dict[str, float] = Field(default_factory=lambda: {
        "query.wikidata.org": 2.0, "www.wikidata.org": 1.0, "en.wikipedia.org": 1.0,
    })
    default_min_interval_s: float = 1.0
    max_retry_after_s: float = 120
    maxlag_s: int = 5
    maxlag_patience_s: float = 900  # total wait for lagged replicas before giving up
    sparql_batch_size: int = Field(default=200, ge=1, le=500)
    wikipedia_batch_size: int = Field(default=50, ge=1, le=50)
    fuzzy_min_matches: int = Field(default=5, ge=0)
    fuzzy_max_players: int = Field(default=500, ge=0)
    auto_accept_threshold: float = Field(default=0.90, ge=0, le=1)
    review_threshold: float = Field(default=0.60, ge=0, le=1)
    min_margin: float = Field(default=0.10, ge=0, le=1)


class DqCfg(BaseModel):
    max_data_age_days: int = Field(default=21, ge=1)        # newest match older than this -> warn
    max_ingest_age_days: int = Field(default=3, ge=1)       # last successful ingest older -> warn
    max_row_drop_pct: float = Field(default=1.0, ge=0)      # fact row count shrinking more -> error
    max_target_mismatches: int = Field(default=50, ge=0)    # Cricsheet target != inn1+1 -> error above
    max_registry_gaps: int = Field(default=0, ge=0)         # players without registry IDs -> error above


class AlertsCfg(BaseModel):
    toast: bool = True                 # Windows desktop notification
    webhook_url: str | None = None     # Slack/Teams/Discord-style incoming webhook (JSON {"text": ...})
    notify_on_warn: bool = False


class OrchestrationCfg(BaseModel):
    enrich_every_days: int = Field(default=7, ge=1)
    full_rebuild_every_days: int = Field(default=7, ge=1)   # transform is incremental in between
    step_retries: int = Field(default=1, ge=0)          # retry a failed network step once
    retry_wait_s: float = Field(default=120, ge=0)


class NlqCfg(BaseModel):
    ollama_url: str = "http://localhost:11434"
    model: str = "qwen2.5-coder:3b"     # fits a busy 16 GB CPU-only laptop; :7b is more accurate
    timeout_s: float = Field(default=300, ge=1)
    temperature: float = 0.0
    num_ctx: int = Field(default=8192, ge=2048)
    max_rows: int = Field(default=200, ge=1, le=10_000)
    query_timeout_s: float = Field(default=20, gt=0)
    max_attempts: int = Field(default=2, ge=1, le=5)   # 1 try + 1 self-repair with the error


class MssqlCfg(BaseModel):
    """Optional SQL Server source (`cricket import-sqlserver`). Put credentials in .env only:
    CRICKET_MSSQL__SERVER / __DATABASE / __USER / __PASSWORD (or __TRUSTED_CONNECTION=true)."""
    server: str | None = None
    database: str | None = None
    user: str | None = None
    password: SecretStr | None = None
    trusted_connection: bool = False                 # Windows auth (domain-joined machines)
    driver: str = "SQL Server"                       # ODBC driver name; "ODBC Driver 17 for SQL Server" etc.
    timeout_s: int = Field(default=15, ge=1)
    target_schema: str = "raw_mssql"
    tables: list[str] = Field(default_factory=list)  # source tables (dbo.<name>) to copy


class DashboardCfg(BaseModel):
    allow_refresh: bool = True                              # show the "Refresh from Cricsheet" button
    refresh_cooldown_min: float = Field(default=10, ge=0)   # min gap after a successful refresh


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="CRICKET_",
        env_nested_delimiter="__",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    paths: PathsCfg = Field(default_factory=PathsCfg)
    duckdb: DuckDBCfg = Field(default_factory=DuckDBCfg)
    http: HttpCfg = Field(default_factory=HttpCfg)
    cricsheet: CricsheetCfg = Field(default_factory=CricsheetCfg)
    ingest: IngestCfg = Field(default_factory=IngestCfg)
    enrich: EnrichCfg = Field(default_factory=EnrichCfg)
    serving_keep: int = Field(default=3, ge=1)  # serving snapshots kept on disk
    dq: DqCfg = Field(default_factory=DqCfg)
    alerts: AlertsCfg = Field(default_factory=AlertsCfg)
    orchestration: OrchestrationCfg = Field(default_factory=OrchestrationCfg)
    nlq: NlqCfg = Field(default_factory=NlqCfg)
    dashboard: DashboardCfg = Field(default_factory=DashboardCfg)
    mssql: MssqlCfg = Field(default_factory=MssqlCfg)

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        sources: list[PydanticBaseSettingsSource] = [init_settings, env_settings, dotenv_settings]
        cfg = _config_file()
        if cfg.exists():
            sources.append(YamlConfigSettingsSource(settings_cls, yaml_file=cfg))
        sources.append(file_secret_settings)
        return tuple(sources)

    def path(self, p: Path) -> Path:
        """Resolve a configured path against the project root (absolute paths pass through)."""
        return p if p.is_absolute() else (PROJECT_ROOT / p)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
