from __future__ import annotations

import io
import zipfile
from pathlib import Path

import httpx
import pytest

from cricket.ingest.download import (
    DownloadError,
    PriorDownload,
    download_file,
    prune_versions,
)

URL = "https://cricsheet.test/downloads/all_json.zip"
LM = "Tue, 03 Nov 2026 18:28:12 GMT"


def _zip_bytes(content: bytes = b"{}") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("1.json", content)
    return buf.getvalue()


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_downloads_then_304(tmp_path: Path):
    body = _zip_bytes()

    def handler(req: httpx.Request) -> httpx.Response:
        if req.headers.get("If-Modified-Since") == LM:
            return httpx.Response(304)
        return httpx.Response(200, content=body, headers={"Last-Modified": LM})

    with _client(handler) as c:
        first = download_file(URL, tmp_path, client=c)
        assert first.status == "downloaded" and first.local_path.exists()
        assert first.local_path.name.startswith("all_json__")

        prior = PriorDownload(first.local_path, first.etag, first.last_modified, first.sha256)
        second = download_file(URL, tmp_path, client=c, prior=prior)
    assert second.status == "not_modified"
    assert second.local_path == first.local_path
    assert len(list(tmp_path.glob("*.zip"))) == 1


def test_same_content_without_304_is_unchanged(tmp_path: Path):
    body = _zip_bytes()
    with _client(lambda r: httpx.Response(200, content=body)) as c:
        first = download_file(URL, tmp_path, client=c)
        prior = PriorDownload(first.local_path, None, None, first.sha256)
        second = download_file(URL, tmp_path, client=c, prior=prior)
    assert second.status == "unchanged"
    assert len(list(tmp_path.glob("*.zip"))) == 1
    assert not list(tmp_path.glob("*.part"))


def test_retries_transient_errors(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda s: None)  # no real waiting
    calls = {"n": 0}
    body = _zip_bytes()

    def handler(req):
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] < 3 else httpx.Response(200, content=body)

    with _client(handler) as c:
        res = download_file(URL, tmp_path, client=c, max_retries=4)
    assert res.status == "downloaded" and calls["n"] == 3


def test_corrupt_zip_is_rejected_and_not_kept(tmp_path: Path):
    with _client(lambda r: httpx.Response(200, content=b"not a zip")) as c, \
            pytest.raises(DownloadError):
        download_file(URL, tmp_path, client=c)
    assert not list(tmp_path.iterdir())


def test_404_fails_fast(tmp_path: Path):
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(404)

    with _client(handler) as c, pytest.raises(DownloadError):
        download_file(URL, tmp_path, client=c, max_retries=4)
    assert calls["n"] == 1


def test_prune_keeps_newest(tmp_path: Path):
    for ts in ("20260101T000000Z", "20260201T000000Z", "20260301T000000Z"):
        (tmp_path / f"all_json__{ts}__abc.zip").write_bytes(b"x")
    deleted = prune_versions(tmp_path, URL, keep=2)
    assert [p.name for p in deleted] == ["all_json__20260101T000000Z__abc.zip"]
