"""Polite HTTP for Wikimedia APIs: serial requests, per-host rate limit, Retry-After-aware
retries, MediaWiki `maxlag` handling, and an on-disk response cache.

Wikimedia rules this module enforces (API:Etiquette, WDQS user manual, User-Agent policy):
  * one request at a time, at least `min_interval_s` apart per host;
  * a descriptive User-Agent (put YOUR contact in CRICKET_HTTP__USER_AGENT);
  * honour HTTP 429/503 Retry-After, and MediaWiki `maxlag` errors, with backoff;
  * cache everything, so a re-run of the same data costs no requests.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from cricket.config import Settings

log = logging.getLogger(__name__)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class HttpError(RuntimeError):
    def __init__(self, msg: str, status: int | None = None):
        super().__init__(msg)
        self.status = status


class ResponseCache:
    """Tiny SQLite cache of successful responses, keyed by method + URL + params/body."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, timeout=30)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(
            """CREATE TABLE IF NOT EXISTS http_cache (
                   key TEXT PRIMARY KEY, url TEXT, body BLOB, fetched_at REAL)"""
        )
        self._db.commit()

    @staticmethod
    def make_key(method: str, url: str, params: dict | None, data: dict | None) -> str:
        blob = json.dumps([method, url, params or {}, data or {}], sort_keys=True, default=str)
        return hashlib.sha256(blob.encode()).hexdigest()

    def get(self, key: str, ttl_s: float) -> bytes | None:
        row = self._db.execute("SELECT body, fetched_at FROM http_cache WHERE key = ?", [key]).fetchone()
        if row and (ttl_s <= 0 or time.time() - row[1] <= ttl_s):
            return row[0]
        return None

    def put(self, key: str, url: str, body: bytes) -> None:
        self._db.execute("INSERT OR REPLACE INTO http_cache VALUES (?, ?, ?, ?)", [key, url, body, time.time()])
        self._db.commit()

    def close(self) -> None:
        self._db.close()


class PoliteHttp:
    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.Client | None = None,
        cache: ResponseCache | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.cfg = settings.enrich
        self.max_retries = settings.http.max_retries
        ua = settings.http.user_agent
        if "@" not in ua and "http" not in ua.lower():
            log.warning(
                "User-Agent has no contact info. Wikimedia may block anonymous clients; set "
                "CRICKET_HTTP__USER_AGENT='cricket-analytics-pipeline/0.1 (you@example.com)' in .env"
            )
        self._own_client = client is None
        self.client = client or httpx.Client(
            headers={"User-Agent": ua, "Accept-Encoding": "gzip"},
            timeout=httpx.Timeout(settings.http.timeout_s, connect=30),
            follow_redirects=True,
        )
        self.cache = cache if cache is not None else ResponseCache(settings.path(self.cfg.cache_path))
        self._sleep, self._clock = sleep, clock
        self._next_ok: dict[str, float] = {}
        self.stats = {"requests": 0, "cache_hits": 0, "retries": 0}

    # -- public -------------------------------------------------------------------------------
    def get_json(self, url: str, params: dict[str, Any], *, ttl_days: float | None = None) -> Any:
        return self._json("GET", url, params=params, data=None, ttl_days=ttl_days)

    def post_json(self, url: str, data: dict[str, Any], *, ttl_days: float | None = None) -> Any:
        return self._json("POST", url, params=None, data=data, ttl_days=ttl_days)

    def close(self) -> None:
        if self._own_client:
            self.client.close()
        self.cache.close()

    # -- internals ----------------------------------------------------------------------------
    def _json(self, method: str, url: str, *, params, data, ttl_days) -> Any:
        ttl_s = (self.cfg.cache_ttl_days if ttl_days is None else ttl_days) * 86400
        key = ResponseCache.make_key(method, url, params, data)
        cached = self.cache.get(key, ttl_s)
        if cached is not None:
            self.stats["cache_hits"] += 1
            return json.loads(cached)
        body = self._request(method, url, params=params, data=data)
        payload = json.loads(body)
        self.cache.put(key, url, body)
        return payload

    def _throttle(self, host: str) -> None:
        interval = self.cfg.min_interval_s.get(host, self.cfg.default_min_interval_s)
        wait = self._next_ok.get(host, 0.0) - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._next_ok[host] = self._clock() + interval

    def _backoff(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), self.cfg.max_retry_after_s)
            except ValueError:
                pass  # HTTP-date form: fall through to exponential backoff
        return min(2 ** attempt + random.uniform(0, 1), self.cfg.max_retry_after_s)

    def _request(self, method: str, url: str, *, params, data) -> bytes:
        host = urlparse(url).hostname or ""
        last_err = ""
        lag_waited, lag_n = 0.0, 0  # maxlag waits have their own, time-based budget
        attempt = 0
        while attempt < self.max_retries:
            attempt += 1
            self._throttle(host)
            self.stats["requests"] += 1
            started = self._clock()
            try:
                resp = self.client.request(method, url, params=params, data=data)
                # Robot policy: if an Action API call took > 1 s, wait 5 s before the next one.
                if "api.php" in url and self._clock() - started > 1.0:
                    self._next_ok[host] = max(self._next_ok.get(host, 0.0), self._clock() + 5.0)
            except httpx.TransportError as exc:
                last_err = repr(exc)
                self.stats["retries"] += 1
                self._sleep(self._backoff(attempt, None))
                continue

            if resp.status_code in _RETRYABLE_STATUS:
                last_err = f"HTTP {resp.status_code}"
                delay = self._backoff(attempt, resp.headers.get("Retry-After"))
                log.warning("%s from %s; retry %d/%d in %.0fs", last_err, host, attempt,
                            self.max_retries, delay)
                self.stats["retries"] += 1
                self._sleep(delay)
                continue
            if resp.status_code == 403 and "robot policy" in resp.text.lower():
                raise HttpError(
                    "Wikimedia refused the request (403, robot policy). Automated clients must send "
                    "a User-Agent with contact details: set CRICKET_HTTP__USER_AGENT="
                    "'cricket-analytics-pipeline/0.1 (you@example.com)' in .env and retry. "
                    "Do not retry without it: repeated violations can lead to an IP block.", 403)
            if resp.status_code >= 400:
                raise HttpError(f"HTTP {resp.status_code} for {url}: {resp.text[:200]}", resp.status_code)

            # MediaWiki reports replica lag as HTTP 200 + error.code == 'maxlag'.
            if "api.php" in url:
                try:
                    err = (resp.json() or {}).get("error") or {}
                except ValueError:
                    err = {}
                if err.get("code") == "maxlag":
                    # Replica lag can last many minutes. Wait it out, doubling the server's
                    # Retry-After up to 60 s, until maxlag_patience_s is spent; it does not use
                    # up the max_retries budget, which is for real failures.
                    last_err = "maxlag"
                    if lag_waited >= self.cfg.maxlag_patience_s:
                        break
                    lag_n += 1
                    base = self._backoff(1, resp.headers.get("Retry-After") or "5")
                    delay = min(base * 2 ** (lag_n - 1), 60.0, self.cfg.maxlag_patience_s - lag_waited)
                    log.info("maxlag on %s; waiting %.0fs (%.0fs so far)", host, delay, lag_waited)
                    self.stats["retries"] += 1
                    self._sleep(delay)
                    lag_waited += delay
                    attempt -= 1
                    continue
                if err:
                    raise HttpError(f"API error from {host}: {err}")
            return resp.content
        raise HttpError(f"giving up on {url} after {attempt} attempts and {lag_waited:.0f}s of maxlag "
                        f"waits ({last_err})")
