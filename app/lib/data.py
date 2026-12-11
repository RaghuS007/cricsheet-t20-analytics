"""Read-only data access for the dashboard.

The app NEVER opens the warehouse. It reads data/serving/CURRENT and opens that snapshot with
read_only=True, so the pipeline can rebuild and publish while people use the app. A new snapshot
is picked up within POINTER_TTL_S seconds, and query caches are keyed by snapshot path, so
stale results can't leak across versions.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd
import streamlit as st

from cricket.config import get_settings
from cricket.publish.snapshot import connect_readonly, current_snapshot

POINTER_TTL_S = 60


def _hosted_data_url() -> str:
    """Set only on the hosted app (Streamlit Community Cloud secrets): the GitHub release holding
    its data. Locally there is no secret, and the app reads the snapshot the pipeline published."""
    url = os.environ.get("CRICKET_DATA_URL", "")
    if not url:
        try:
            url = str(st.secrets.get("CRICKET_DATA_URL", ""))
        except Exception:  # no secrets file at all (the usual local case)
            url = ""
    return url.strip()


HOSTED_DATA_URL = _hosted_data_url()
HOSTED = bool(HOSTED_DATA_URL)


class NoSnapshotError(RuntimeError):
    pass


@st.cache_data(ttl=3600, show_spinner="Fetching the latest data (a minute or two after each update)...")
def _sync_hosted() -> str:
    from cricket.deploy import sync
    s = get_settings()
    return sync(s.path(s.paths.serving_dir), HOSTED_DATA_URL)


@st.cache_data(ttl=POINTER_TTL_S, show_spinner=False)
def snapshot_path() -> str:
    s = get_settings()
    if HOSTED:
        from cricket.deploy import DeployError
        try:
            _sync_hosted()
        except DeployError as exc:
            raise NoSnapshotError(f"The data could not be loaded: {exc}") from exc
    path = current_snapshot(s.path(s.paths.serving_dir))
    if path is None:
        raise NoSnapshotError("No data yet. In a terminal in the project folder run `cricket run-all` "
                              "(about 10 minutes the first time), then reload this page.")
    return str(path)


@st.cache_resource(show_spinner=False, max_entries=3)
def _connection(path: str) -> duckdb.DuckDBPyConnection:
    return connect_readonly(path)  # hardened: no file/network access, settings locked


@st.cache_data(show_spinner=False, max_entries=2000, ttl=24 * 3600)
def _run(path: str, sql: str, params: tuple) -> pd.DataFrame:
    # A cursor is a separate connection to the same database: safe across Streamlit threads.
    cur = _connection(path).cursor()
    try:
        return cur.execute(sql, list(params)).df()
    finally:
        cur.close()


def query(sql: str, params: list | tuple = ()) -> pd.DataFrame:
    return _run(snapshot_path(), sql, tuple(params))


def scalar_row(sql: str, params: list | tuple = ()) -> dict:
    df = query(sql, params)
    return {} if df.empty else df.iloc[0].to_dict()


# --- filters ----------------------------------------------------------------------------------

PHASES = ("powerplay", "middle", "death")


@dataclass(frozen=True)
class Filters:
    gender: str = "male"
    match_format: str = "t20"                   # t20 | odi (+ domestic one-day) | test (+ first-class)
    team_types: tuple[str, ...] = ("club", "international")
    competitions: tuple[str, ...] = ()          # competition_key; empty = all
    seasons: tuple[int, int] = (2000, 2100)
    franchise: str | None = None                # franchise_name
    venue_key: str | None = None
    phases: tuple[str, ...] = field(default=PHASES)
    full_members: bool = False                  # internationals: only those with an ICC full member

    def match_set(self) -> tuple[str, list]:
        """SQL selecting match_keys allowed by the match-level filters (not team/phase)."""
        sql = ["SELECT match_key FROM marts.mart_match_context WHERE gender = ? AND match_format = ?"]
        params: list = [self.gender, self.match_format]
        sql.append(f"AND team_type IN ({', '.join('?' * len(self.team_types))})")
        params += list(self.team_types)
        if self.competitions:
            sql.append(f"AND competition_key IN ({', '.join('?' * len(self.competitions))})")
            params += list(self.competitions)
        sql.append("AND season_start_year BETWEEN ? AND ?")
        params += [self.seasons[0], self.seasons[1]]
        if self.full_members:
            sql.append("AND (team_type <> 'international' OR involves_full_member)")
        if self.venue_key:
            sql.append("AND venue_key = ?")
            params.append(self.venue_key)
        return " ".join(sql), params

    @property
    def has_phases(self) -> bool:
        """Multi-day cricket has no overs limit, so no powerplay / middle / death."""
        return self.match_format != "test"

    def phase_sql(self, col: str = "phase") -> tuple[str, list]:
        if not self.has_phases or set(self.phases) == set(PHASES) or not self.phases:
            return "TRUE", []
        return f"{col} IN ({', '.join('?' * len(self.phases))})", list(self.phases)


def current_filters() -> Filters:
    """Set by the sidebar in streamlit_app.py; defaults when a page runs on its own (tests)."""
    return st.session_state.get("filters") or Filters()


# --- dimension lookups (cached) -------------------------------------------------------------

def competitions(gender: str, team_types: tuple[str, ...], match_format: str = "t20") -> pd.DataFrame:
    return query(f"""
        SELECT competition_key, competition_short_name, competition_name, competition_type, n_matches
        FROM core.dim_competition
        WHERE gender = ? AND match_format = ? AND competition_type IN ({', '.join('?' * len(team_types))})
        ORDER BY n_matches DESC
    """, [gender, match_format, *team_types])


def season_bounds() -> tuple[int, int]:
    r = scalar_row("SELECT min(season_start_year) AS lo, max(season_start_year) AS hi FROM core.dim_season")
    return int(r["lo"]), int(r["hi"])


def snapshot_info() -> dict:
    return scalar_row("SELECT * FROM meta.snapshot_info")


def is_enriched() -> bool:
    return bool(scalar_row(
        "SELECT count(*) FILTER (WHERE wikidata_qid IS NOT NULL) AS n FROM core.dim_player").get("n", 0))


def db_path() -> Path:
    return Path(snapshot_path())
