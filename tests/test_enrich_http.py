import httpx
import pytest

from cricket.enrich.http import HttpError, PoliteHttp, ResponseCache


class FakeClock:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def make(settings, handler, tmp_path):
    clock = FakeClock()
    http = PoliteHttp(settings, client=httpx.Client(transport=httpx.MockTransport(handler)),
                      cache=ResponseCache(tmp_path / "c.sqlite"), sleep=clock.sleep, clock=clock.now)
    return http, clock


def test_cache_prevents_second_request(settings, tmp_path):
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(200, json={"ok": 1})

    http, _ = make(settings, handler, tmp_path)
    url = "https://en.wikipedia.org/w/api.php"
    assert http.get_json(url, {"a": 1}) == {"ok": 1}
    assert http.get_json(url, {"a": 1}) == {"ok": 1}
    assert len(calls) == 1 and http.stats["cache_hits"] == 1


def test_rate_limit_spaces_requests_per_host(settings, tmp_path):
    http, clock = make(settings, lambda r: httpx.Response(200, json={}), tmp_path)
    for i in range(3):
        http.get_json("https://query.wikidata.org/sparql", {"q": i})
    # 2.0 s minimum interval for the SPARQL host -> two waits of 2 s
    assert clock.sleeps == [2.0, 2.0]


def test_429_honours_retry_after(settings, tmp_path):
    seq = iter([httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200, json={"x": 1})])
    http, clock = make(settings, lambda r: next(seq), tmp_path)
    assert http.post_json("https://query.wikidata.org/sparql", {"query": "q"}) == {"x": 1}
    assert 7.0 in clock.sleeps


def test_maxlag_error_is_retried(settings, tmp_path):
    seq = iter([httpx.Response(200, json={"error": {"code": "maxlag", "info": "lagged"}},
                               headers={"Retry-After": "5"}),
                httpx.Response(200, json={"query": {}})])
    http, clock = make(settings, lambda r: next(seq), tmp_path)
    assert http.get_json("https://en.wikipedia.org/w/api.php", {"t": 1}) == {"query": {}}
    assert 5.0 in clock.sleeps


def test_404_is_not_retried(settings, tmp_path):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(404, text="nope")

    http, _ = make(settings, handler, tmp_path)
    with pytest.raises(HttpError):
        http.get_json("https://en.wikipedia.org/w/api.php", {})
    assert len(calls) == 1


def test_robot_policy_403_fails_fast_with_guidance(settings, tmp_path):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(403, text="Please respect our robot policy https://w.wiki/4wJS")

    http, _ = make(settings, handler, tmp_path)
    with pytest.raises(HttpError, match="CRICKET_HTTP__USER_AGENT"):
        http.post_json("https://query.wikidata.org/sparql", {"query": "q"})
    assert len(calls) == 1  # never hammer a server that has refused us


def test_long_maxlag_is_waited_out(settings, tmp_path):
    """More maxlag replies than max_retries: still retried, with growing waits."""
    lag = httpx.Response(200, json={"error": {"code": "maxlag", "info": "lagged"}}, headers={"Retry-After": "5"})
    seq = iter([lag] * 8 + [httpx.Response(200, json={"query": {}})])
    http, clock = make(settings, lambda r: next(seq), tmp_path)
    assert http.get_json("https://www.wikidata.org/w/api.php", {"t": 2}) == {"query": {}}
    assert {5.0, 10.0, 20.0, 40.0, 60.0} <= set(clock.sleeps)


def test_maxlag_gives_up_after_patience(settings, tmp_path):
    settings.enrich.maxlag_patience_s = 30
    lag = httpx.Response(200, json={"error": {"code": "maxlag", "info": "lagged"}}, headers={"Retry-After": "5"})
    http, clock = make(settings, lambda r: lag, tmp_path)
    with pytest.raises(HttpError, match="maxlag"):
        http.get_json("https://www.wikidata.org/w/api.php", {"t": 3})
    assert sum(s for s in clock.sleeps if s >= 5) <= 31
