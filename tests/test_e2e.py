"""End-to-end: the real CLI over the 12-match Cricsheet fixture, in a temp directory.

ingest (offline zip + registry) -> transform (dbt build + tests) -> dq -> publish -> query snapshot.
Every data path is redirected to tmp via environment variables, so this never touches your
real warehouse. ~1-2 min, mostly dbt start-up. Run with:  pytest -m e2e
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"
pytestmark = pytest.mark.e2e


def _cli(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, "-m", "cricket", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=900)
    if proc.returncode != 0:
        raise AssertionError(f"`cricket {' '.join(args)}` exited {proc.returncode}\n"
                             f"STDOUT:\n{proc.stdout[-3000:]}\nSTDERR:\n{proc.stderr[-3000:]}")
    return proc


@pytest.fixture(scope="module")
def env(tmp_path_factory) -> dict[str, str]:
    d = tmp_path_factory.mktemp("e2e")
    e = {k: v for k, v in os.environ.items() if not k.startswith("CRICKET_")}
    e.update({
        "CRICKET_PATHS__WAREHOUSE": str(d / "warehouse" / "cricket.duckdb"),
        "CRICKET_PATHS__RAW_ZIP_DIR": str(d / "zips"),
        "CRICKET_PATHS__EXTRACT_DIR": str(d / "extracted"),
        "CRICKET_PATHS__REGISTRY_DIR": str(d / "registry"),
        "CRICKET_PATHS__SERVING_DIR": str(d / "serving"),
        "CRICKET_PATHS__LOGS_DIR": str(d / "logs"),
        "CRICKET_ENRICH__REVIEW_DB": str(d / "review.sqlite"),
        "CRICKET_ENRICH__CACHE_PATH": str(d / "cache.sqlite"),
        "CRICKET_DUCKDB__MEMORY_LIMIT": "2GB",
        "CRICKET_ALERTS__TOAST": "false",
        "CRICKET_DQ__MAX_DATA_AGE_DAYS": "100000",   # fixture matches are old by design
        "CRICKET_DQ__MAX_INGEST_AGE_DAYS": "100000",
        "PYTHONIOENCODING": "utf-8",
    })
    e["_TMP"] = str(d)
    return e


def test_pipeline_end_to_end(env):
    tmp = Path(env["_TMP"])
    _cli(["ingest", "--zip", str(FIX / "cricsheet_sample.zip"),
          "--people-csv", str(FIX / "people.csv"), "--names-csv", str(FIX / "names.csv")], env)
    # idempotent: a second load changes nothing
    _cli(["ingest", "--zip", str(FIX / "cricsheet_sample.zip")], env)
    out = _cli(["transform"], env).stdout
    assert '"error"' not in out and '"fail"' not in out
    dq = json.loads(_cli(["dq"], env).stdout)
    assert dq["ok"], dq
    _cli(["publish"], env)

    ptr = tmp / "serving" / "CURRENT"
    snap = tmp / "serving" / ptr.read_text().strip()
    with duckdb.connect(str(snap), read_only=True) as con:
        q = lambda s: con.execute(s).fetchall()  # noqa: E731
        assert q("SELECT count(*) FROM core.fact_match") == [(12,)]
        # edge cases survived the whole pipeline
        assert q("SELECT decided_by FROM core.fact_match WHERE match_key = '1473469'") == [("super_over",)]
        assert q("SELECT decided_by FROM core.fact_match WHERE match_key = '287862'") == [("bowl_out",)]
        assert q("SELECT is_dls FROM core.fact_match WHERE match_key = '980999'") == [(True,)]
        assert q("SELECT result_type FROM core.fact_match WHERE match_key = '951319'") == [("no_result",)]
        assert q("SELECT DISTINCT balls_per_over FROM core.fact_innings WHERE match_key = '1521264'") == [(5,)]
        assert q("SELECT count(*) > 0 FROM core.bridge_match_player WHERE is_impact_player_in") == [(True,)]
        # retired hurt is recorded but never counts as a dismissal
        n_rh, n_rh_out = q("SELECT count(*), count(*) FILTER (WHERE is_batter_dismissal) "
                           "FROM core.fact_wicket WHERE dismissal_kind = 'retired hurt'")[0]
        assert n_rh >= 1 and n_rh_out == 0
        # runs reconcile from balls to marts
        assert q("SELECT sum(runs) FROM marts.mart_batting_innings") == \
               q("SELECT sum(runs_batter) FROM core.fact_delivery WHERE NOT is_super_over")
