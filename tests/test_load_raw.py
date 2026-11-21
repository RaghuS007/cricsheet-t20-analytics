from __future__ import annotations

from pathlib import Path

from conftest import build_zip, make_match

from cricket.ingest.load_raw import load_zip


def _base_members() -> dict[str, bytes]:
    return {
        "README.txt": b"Cricsheet readme",
        "1001.json": make_match("T20", "male"),
        "1002.json": make_match("IT20", "female"),
        "1003.json": make_match("ODI"),           # out of scope: prefiltered by regex
        "1004.json": make_match("Test"),          # out of scope
        "1005.json": b'{"meta": {}, "info": {',   # truncated / invalid JSON
    }


def test_first_load_keeps_only_t20_and_records_everything(con, settings, tmp_path: Path):
    z = build_zip(tmp_path / "all_json.zip", _base_members())
    st = load_zip(con, z, settings=settings, run_id="r1", full_scan=True)

    assert st.members_total == 5  # README ignored
    assert st.inserted == 2
    assert st.prefiltered_out_of_scope == 2
    assert st.invalid_json == 1

    rows = con.execute("SELECT match_id, match_type, gender, revision, load_count "
                       "FROM raw.match_json ORDER BY 1").fetchall()
    assert rows == [("1001", "T20", "male", 1, 1), ("1002", "IT20", "female", 1, 1)]

    statuses = dict(con.execute("SELECT match_id, status FROM raw.ingest_manifest").fetchall())
    assert statuses == {"1001": "included", "1002": "included", "1003": "out_of_scope",
                        "1004": "out_of_scope", "1005": "invalid_json"}

    # payload is valid JSON and queryable
    team = con.execute("SELECT payload->>'$.info.teams[0]' FROM raw.match_json "
                       "WHERE match_id='1001'").fetchone()[0]
    assert team == "Alpha"
    # extraction scratch folder is cleaned up
    assert not any(settings.path(settings.paths.extract_dir).rglob("*.json"))


def test_rerun_is_idempotent(con, settings, tmp_path: Path):
    z = build_zip(tmp_path / "all_json.zip", _base_members())
    load_zip(con, z, settings=settings, run_id="r1", full_scan=True)
    before = con.execute("SELECT * FROM raw.match_json ORDER BY match_id").fetchall()

    st = load_zip(con, z, settings=settings, run_id="r2", full_scan=True)
    assert st.skipped_unchanged == 5
    assert st.candidates == 0 and st.inserted == 0 and st.updated == 0
    after = con.execute("SELECT * FROM raw.match_json ORDER BY match_id").fetchall()
    assert before == after
    assert con.execute("SELECT count(*) FROM raw.match_json_history").fetchone()[0] == 0


def test_rescan_does_not_duplicate_or_bump_versions(con, settings, tmp_path: Path):
    z = build_zip(tmp_path / "all_json.zip", _base_members())
    load_zip(con, z, settings=settings, run_id="r1", full_scan=True)
    st = load_zip(con, z, settings=settings, run_id="r2", full_scan=True, rescan=True)
    assert st.inserted == 0 and st.updated == 0
    assert con.execute("SELECT max(load_count) FROM raw.match_json").fetchone()[0] == 1


def test_corrected_match_updates_and_archives_old_version(con, settings, tmp_path: Path):
    load_zip(con, build_zip(tmp_path / "v1.zip", {"1001.json": make_match(runs=4)}),
             settings=settings, run_id="r1", full_scan=False)
    st = load_zip(con, build_zip(tmp_path / "v2.zip", {"1001.json": make_match(revision=2, runs=6)}),
                  settings=settings, run_id="r2", full_scan=False)
    assert st.updated == 1 and st.inserted == 0

    rev, cnt, runs = con.execute(
        "SELECT revision, load_count, "
        "payload->>'$.innings[0].overs[0].deliveries[0].runs.total' FROM raw.match_json"
    ).fetchone()
    assert (rev, cnt, runs) == (2, 2, "6")
    hist = con.execute("SELECT match_id, revision, superseded_by_run_id "
                       "FROM raw.match_json_history").fetchall()
    assert hist == [("1001", 1, "r2")]


def test_full_scan_flags_removed_and_restores(con, settings, tmp_path: Path):
    members = {f"{i}.json": make_match() for i in range(2001, 2005)}
    load_zip(con, build_zip(tmp_path / "a.zip", members), settings=settings, run_id="r1",
             full_scan=True)

    smaller = dict(members)
    smaller.pop("2004.json")
    st = load_zip(con, build_zip(tmp_path / "b.zip", smaller), settings=settings, run_id="r2",
                  full_scan=True)
    assert st.marked_removed == 1
    removed = con.execute("SELECT match_id FROM raw.match_json "
                          "WHERE removed_from_source_at IS NOT NULL").fetchall()
    assert removed == [("2004",)]

    st = load_zip(con, build_zip(tmp_path / "c.zip", members), settings=settings, run_id="r3",
                  full_scan=True)
    assert st.restored == 1


def test_incremental_zip_never_flags_removals(con, settings, tmp_path: Path):
    load_zip(con, build_zip(tmp_path / "a.zip", {"1.json": make_match(), "2.json": make_match()}),
             settings=settings, run_id="r1", full_scan=True)
    st = load_zip(con, build_zip(tmp_path / "recent.zip", {"3.json": make_match()}),
                  settings=settings, run_id="r2", full_scan=False)
    assert st.inserted == 1 and st.marked_removed == 0


def test_truncated_full_zip_does_not_mass_flag(con, settings, tmp_path: Path):
    members = {f"{i}.json": make_match() for i in range(1, 11)}
    load_zip(con, build_zip(tmp_path / "a.zip", members), settings=settings, run_id="r1",
             full_scan=True)
    st = load_zip(con, build_zip(tmp_path / "tiny.zip", {"1.json": make_match()}),
                  settings=settings, run_id="r2", full_scan=True)
    assert st.removal_check_skipped and st.marked_removed == 0


def test_zip_slip_member_names_are_neutralised(con, settings, tmp_path: Path):
    z = build_zip(tmp_path / "evil.zip", {"../../outside/3001.json": make_match()})
    load_zip(con, z, settings=settings, run_id="r1", full_scan=False)
    assert not (tmp_path / "outside").exists()
    assert con.execute("SELECT count(*) FROM raw.match_json").fetchone()[0] == 1


def test_payload_minified_but_hash_is_of_original_bytes(con, settings, tmp_path: Path):
    import hashlib
    original = make_match()
    load_zip(con, build_zip(tmp_path / "a.zip", {"1.json": original}), settings=settings,
             run_id="r1", full_scan=False)
    sha, text = con.execute("SELECT sha256, payload::VARCHAR FROM raw.match_json").fetchone()
    assert sha == hashlib.sha256(original).hexdigest()
    assert "\n" not in text and len(text) < len(original)


def test_minify_can_be_disabled(con, settings, tmp_path: Path):
    settings.ingest.minify_payload = False
    original = make_match()
    load_zip(con, build_zip(tmp_path / "a.zip", {"1.json": original}), settings=settings,
             run_id="r1", full_scan=False)
    assert con.execute("SELECT payload::VARCHAR FROM raw.match_json").fetchone()[0] == original.decode()
