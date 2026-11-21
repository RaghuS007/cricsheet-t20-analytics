"""Shared fixtures: isolated settings per test and tiny Cricsheet-shaped match files."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import duckdb
import pytest

from cricket.config import CricsheetCfg, DuckDBCfg, IngestCfg, PathsCfg, Settings
from cricket.db import apply_raw_ddl


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    d = tmp_path / "data"
    return Settings(
        paths=PathsCfg(
            raw_zip_dir=d / "raw" / "zips",
            extract_dir=d / "raw" / "extracted",
            registry_dir=d / "raw" / "registry",
            warehouse=d / "warehouse" / "test.duckdb",
            serving_dir=d / "serving",
            logs_dir=tmp_path / "logs",
        ),
        duckdb=DuckDBCfg(memory_limit="1GB", threads=2, lock_timeout_s=1),
        cricsheet=CricsheetCfg(base_url="https://cricsheet.test"),
        ingest=IngestCfg(batch_size=2, min_full_scan_ratio=0.5),  # small batches exercise batching
    )


@pytest.fixture
def con(settings: Settings):
    wh = settings.path(settings.paths.warehouse)
    wh.parent.mkdir(parents=True, exist_ok=True)
    c = duckdb.connect(str(wh))
    apply_raw_ddl(c)
    yield c
    c.close()


def make_match(match_type: str = "T20", gender: str = "male", revision: int = 1,
               date: str = "2024-04-01", runs: int = 4) -> bytes:
    """Minimal document with the same top-level shape as Cricsheet JSON."""
    doc = {
        "meta": {"data_version": "1.1.0", "created": "2024-04-02", "revision": revision},
        "info": {
            "balls_per_over": 6,
            "dates": [date],
            "gender": gender,
            "match_type": match_type,
            "match_type_number": 99,
            "teams": ["Alpha", "Beta"],
            "registry": {"people": {"A Batter": "aaaa1111", "B Bowler": "bbbb2222"}},
        },
        "innings": [
            {
                "team": "Alpha",
                "overs": [
                    {"over": 0, "deliveries": [
                        {"batter": "A Batter", "bowler": "B Bowler", "non_striker": "C Other",
                         "runs": {"batter": runs, "extras": 0, "total": runs}}
                    ]}
                ],
            }
        ],
    }
    return json.dumps(doc, indent=2).encode()


def build_zip(path: Path, members: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path
