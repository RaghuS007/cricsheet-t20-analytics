"""Polite, resumable-safe file downloads with conditional GET and content hashing.

Change detection works in two layers, because servers and CDNs differ:
1. HTTP: If-None-Match / If-Modified-Since -> 304 means "skip". (Cricsheet currently sends
   Last-Modified but no ETag.)
2. Content: if the server returns 200 anyway, an unchanged SHA-256 means "skip".

Files are streamed to a .part file and only renamed into place once complete and (for zips)
CRC-verified, so a crash never leaves a truncated file that looks valid.
"""

from __future__ import annotations

import hashlib
import logging
import os
import uuid
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Literal
from urllib.parse import urlparse

import httpx
from tenacity import (
    Retrying,
    before_sleep_log,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
    wait_random,
)

from cricket.config import Settings

log = logging.getLogger(__name__)

DownloadStatus = Literal["downloaded", "not_modified", "unchanged"]


class DownloadError(RuntimeError):
    """Non-retryable download failure (bad zip, 4xx, ...)."""


class IncompleteDownloadError(RuntimeError):
    """Body shorter than Content-Length: retryable."""


@dataclass(frozen=True)
class PriorDownload:
    """What we know from the last successful download of the same URL."""

    local_path: Path | None
    etag: str | None
    last_modified: str | None
    sha256: str | None


@dataclass(frozen=True)
class DownloadResult:
    url: str
    status: DownloadStatus
    http_status: int
    local_path: Path
    etag: str | None
    last_modified: str | None
    sha256: str
    bytes: int


def make_client(settings: Settings) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": settings.http.user_agent},
        timeout=httpx.Timeout(settings.http.timeout_s, connect=30),
        follow_redirects=True,
    )


def _is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, (httpx.TransportError, IncompleteDownloadError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (408, 425, 429, 500, 502, 503, 504)
    return False


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def _url_name(url: str) -> tuple[str, str]:
    """('all_json', '.zip') from https://cricsheet.org/downloads/all_json.zip"""
    name = PurePosixPath(urlparse(url).path).name or "download"
    p = PurePosixPath(name)
    return p.stem, p.suffix


def _verify_zip(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as zf:
            bad = zf.testzip()  # reads every member and checks CRC32
    except zipfile.BadZipFile as exc:
        raise DownloadError(f"{path.name} is not a valid zip: {exc}") from exc
    if bad is not None:
        raise DownloadError(f"{path.name}: CRC check failed for member {bad!r}")


def download_file(
    url: str,
    dest_dir: Path,
    *,
    client: httpx.Client,
    prior: PriorDownload | None = None,
    max_retries: int = 4,
) -> DownloadResult:
    """Download `url` into `dest_dir` as <stem>__<UTC ts>__<sha12><suffix>, unless unchanged."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem, suffix = _url_name(url)
    prior_ok = prior is not None and prior.local_path is not None and prior.local_path.exists()

    def attempt() -> DownloadResult:
        headers: dict[str, str] = {}
        if prior_ok:
            assert prior is not None
            if prior.etag:
                headers["If-None-Match"] = prior.etag
            if prior.last_modified:
                headers["If-Modified-Since"] = prior.last_modified

        tmp = dest_dir / f"{stem}.{uuid.uuid4().hex[:8]}.part"
        try:
            with client.stream("GET", url, headers=headers) as resp:
                if resp.status_code == 304 and prior_ok:
                    assert prior is not None and prior.local_path is not None
                    log.info("not modified (304): %s", url)
                    return DownloadResult(
                        url=url,
                        status="not_modified",
                        http_status=304,
                        local_path=prior.local_path,
                        etag=prior.etag,
                        last_modified=prior.last_modified,
                        sha256=prior.sha256 or sha256_file(prior.local_path),
                        bytes=prior.local_path.stat().st_size,
                    )
                if 400 <= resp.status_code < 500 and resp.status_code not in (408, 425, 429):
                    raise DownloadError(f"HTTP {resp.status_code} for {url}")
                resp.raise_for_status()

                h = hashlib.sha256()
                n = 0
                with tmp.open("wb") as f:
                    for chunk in resp.iter_bytes(1 << 20):
                        f.write(chunk)
                        h.update(chunk)
                        n += len(chunk)
                expected = resp.headers.get("Content-Length")
                # Content-Length is the encoded size; only compare when no compression was used.
                if expected and not resp.headers.get("Content-Encoding") and int(expected) != n:
                    raise IncompleteDownloadError(f"{url}: got {n} bytes, expected {expected}")
                etag = resp.headers.get("ETag")
                last_modified = resp.headers.get("Last-Modified")
                http_status = resp.status_code

            digest = h.hexdigest()
            if prior_ok and prior is not None and prior.sha256 == digest:
                assert prior.local_path is not None
                log.info("content unchanged (sha256 match): %s", url)
                return DownloadResult(
                    url=url,
                    status="unchanged",
                    http_status=http_status,
                    local_path=prior.local_path,
                    etag=etag,
                    last_modified=last_modified,
                    sha256=digest,
                    bytes=n,
                )

            if suffix.lower() == ".zip":
                _verify_zip(tmp)
            final = dest_dir / f"{stem}__{datetime.now(UTC):%Y%m%dT%H%M%SZ}__{digest[:12]}{suffix}"
            os.replace(tmp, final)
            log.info("downloaded %s -> %s (%.1f MB)", url, final.name, n / 1e6)
            return DownloadResult(
                url=url,
                status="downloaded",
                http_status=http_status,
                local_path=final,
                etag=etag,
                last_modified=last_modified,
                sha256=digest,
                bytes=n,
            )
        finally:
            tmp.unlink(missing_ok=True)

    retrying = Retrying(
        stop=stop_after_attempt(max_retries),
        wait=wait_exponential(multiplier=2, max=60) + wait_random(0, 2),
        retry=retry_if_exception(_is_retryable),
        before_sleep=before_sleep_log(log, logging.WARNING),
        reraise=True,
    )
    return retrying(attempt)


def prune_versions(dest_dir: Path, url: str, keep: int) -> list[Path]:
    """Delete all but the newest `keep` versioned copies of `url`. Returns deleted paths."""
    stem, suffix = _url_name(url)
    versions = sorted(dest_dir.glob(f"{stem}__*{suffix}"), key=lambda p: p.name, reverse=True)
    deleted: list[Path] = []
    for old in versions[keep:]:
        try:
            old.unlink()
            deleted.append(old)
        except PermissionError:  # Windows: file open elsewhere; retry next run
            log.warning("could not delete %s (in use); will retry next run", old.name)
    return deleted
