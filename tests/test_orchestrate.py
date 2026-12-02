"""Orchestration safety rules, with the real steps replaced by fakes."""

from __future__ import annotations

import pytest

from cricket import orchestrate
from cricket.dq import alerts


@pytest.fixture
def fakes(monkeypatch, settings):
    calls: list[str] = []
    dq_result = {"ok": True, "errors": [], "warnings": []}
    monkeypatch.setattr("cricket.ingest.pipeline.run_ingest", lambda s, r: calls.append("ingest"))
    monkeypatch.setattr("cricket.transform.run_transform",
                        lambda s, r, select=None, full_refresh=False: calls.append(f"transform:{select}"))
    monkeypatch.setattr("cricket.enrich.pipeline.run_enrich", lambda s, r: calls.append("enrich"))
    monkeypatch.setattr("cricket.dq.checks.run_dq", lambda s, r: (calls.append("dq"), dq_result)[1])
    monkeypatch.setattr("cricket.publish.snapshot.publish",
                        lambda s, r: (calls.append("publish"), {"snapshot": "x"})[1])
    monkeypatch.setattr(orchestrate, "_enrich_due", lambda s: True)
    settings.orchestration.retry_wait_s = 0
    return calls, dq_result


def test_happy_path_order_and_enrich_skipped_without_contact(fakes, settings):
    calls, _ = fakes
    settings.http.user_agent = "anon/0.1"
    out = orchestrate.run_all(settings, "r1")
    assert calls == ["ingest", "transform:None", "dq", "publish"]
    assert out["steps"]["enrich"]["status"] == "skipped"


def test_enrich_runs_when_contact_set_and_rebuilds_dim_player(fakes, settings):
    calls, _ = fakes
    settings.http.user_agent = "pipeline/0.1 (someone@example.com)"
    orchestrate.run_all(settings, "r1")
    assert calls == ["ingest", "transform:None", "enrich", "transform:stg_enrich__player_attributes+",
                     "dq", "publish"]


def test_dq_failure_blocks_publish(fakes, settings):
    calls, dq_result = fakes
    dq_result.update(ok=False, errors=[{"check_name": "row_count:core.fact_delivery"}])
    with pytest.raises(orchestrate.PipelineFailed, match="NOT published"):
        orchestrate.run_all(settings, "r1", skip_enrich=True)
    assert "publish" not in calls


def test_network_step_is_retried_once(monkeypatch, fakes, settings):
    calls, _ = fakes
    attempts = {"n": 0}

    def flaky(s, r):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ConnectionError("blip")
        calls.append("ingest")

    monkeypatch.setattr("cricket.ingest.pipeline.run_ingest", flaky)
    orchestrate.run_all(settings, "r1", skip_enrich=True)
    assert attempts["n"] == 2 and calls[0] == "ingest"


def test_alert_writes_log_and_posts_webhook(monkeypatch, settings):
    posted = {}

    class Resp:
        def raise_for_status(self):
            return None

    monkeypatch.setattr(alerts.httpx, "post", lambda url, json, timeout: (posted.update(url=url, json=json), Resp())[1])
    settings.alerts.toast = False
    settings.alerts.webhook_url = "https://hooks.example.test/x"
    sent = alerts.notify(settings, "Cricket pipeline FAILED", "dq gate failed")
    assert sent == {"log": True, "toast": False, "webhook": True}
    assert "dq gate failed" in posted["json"]["text"]
    assert "FAILED" in (settings.path(settings.paths.logs_dir) / "alerts.log").read_text()
