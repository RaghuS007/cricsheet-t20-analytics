"""cricket.deploy.sync: the hosted app's download of the published snapshot."""

import functools
import gzip
import hashlib
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import duckdb
import pytest

from cricket.deploy import DeployError, sync
from cricket.publish.snapshot import current_snapshot


@pytest.fixture
def release(tmp_path):
    """A folder served over HTTP, standing in for the GitHub release."""
    root = tmp_path / "release"
    root.mkdir()
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(root))
    handler.log_message = lambda *a: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield root, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def put_snapshot(root, tmp_path, name, value, sha=None):
    db = tmp_path / name
    con = duckdb.connect(str(db))
    con.execute("CREATE TABLE t AS SELECT ? AS v", [value])
    con.close()
    gz = root / (name + ".gz")
    gz.write_bytes(gzip.compress(db.read_bytes()))
    digest = sha or hashlib.sha256(gz.read_bytes()).hexdigest()
    (root / "manifest.json").write_text(json.dumps({"snapshot": name, "asset": gz.name, "sha256": digest}))


def read_value(serving):
    con = duckdb.connect(str(current_snapshot(serving)), read_only=True)
    try:
        return con.execute("SELECT v FROM t").fetchone()[0]
    finally:
        con.close()


def test_downloads_then_follows_updates(release, tmp_path):
    root, url = release
    serving = tmp_path / "serving"
    put_snapshot(root, tmp_path, "cricket_1.duckdb", 1)
    assert sync(serving, url) == "cricket_1.duckdb" and read_value(serving) == 1
    assert sync(serving, url) == "cricket_1.duckdb"  # already there: nothing downloaded
    put_snapshot(root, tmp_path, "cricket_2.duckdb", 2)
    assert sync(serving, url) == "cricket_2.duckdb" and read_value(serving) == 2
    assert not (serving / "cricket_1.duckdb").exists()  # the old one is pruned
    assert not list(serving.glob("*.gz*")) and not list(serving.glob("*.building"))


def test_bad_checksum_is_refused(release, tmp_path):
    root, url = release
    put_snapshot(root, tmp_path, "cricket_1.duckdb", 1, sha="0" * 64)
    with pytest.raises(DeployError, match="checksum"):
        sync(tmp_path / "serving", url)
    assert current_snapshot(tmp_path / "serving") is None


def test_unreachable_manifest_keeps_what_is_on_disk(release, tmp_path):
    root, url = release
    serving = tmp_path / "serving"
    put_snapshot(root, tmp_path, "cricket_1.duckdb", 1)
    sync(serving, url)
    (root / "manifest.json").unlink()
    assert sync(serving, url) == "cricket_1.duckdb"
    with pytest.raises(DeployError, match="manifest"):
        sync(tmp_path / "empty", url)
