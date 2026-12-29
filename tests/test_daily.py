from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from stocklens import api, daily, tracker


def test_schedule():
    assert len(daily.CORE) == len(set(daily.CORE)) == 50
    for month, day, hour, minute, ready in [
        (12, 29, 21, 44, False),
        (12, 29, 21, 45, True),
        (12, 24, 18, 45, True),
        (12, 25, 22, 17, False),
        (12, 26, 22, 17, False),
        (7, 8, 20, 45, True),
    ]:
        now = datetime(2026, month, day, hour, minute, tzinfo=UTC)
        assert daily.session_day(now) == (now.date() if ready else None)


def test_scheduler_rejects_untrusted_workflows(monkeypatch):
    client = TestClient(api.app)
    path = "/api/daily/forecast"
    assert client.post(path).status_code == 403
    monkeypatch.setattr(
        daily._keys, "get_signing_key_from_jwt", lambda t: SimpleNamespace(key="test")
    )
    claims = {
        "workflow_ref": daily.WORKFLOW,
        "ref": "refs/heads/main",
        "repository": "snehpatel0603/StockLens",
        "event_name": "schedule",
    }

    def decode(token, key, **kw):
        assert kw["issuer"] == daily.ISSUER and kw["audience"] == daily.AUD
        assert kw["algorithms"] == ["RS256"]
        return claims

    monkeypatch.setattr(daily.jwt, "decode", decode)
    monkeypatch.setattr(daily, "session_day", lambda now: None)
    headers = {"Authorization": "Bearer test"}
    assert client.post(path, headers=headers).json() == {"state": "closed"}
    for k in claims:
        with monkeypatch.context() as m:
            m.setitem(claims, k, "untrusted")
            assert client.post(path, headers=headers).status_code == 403


@pytest.mark.parametrize("personal", [True, False])
def test_claim_and_record(monkeypatch, personal):
    day = date(2026, 12, 29)
    snap = SimpleNamespace(symbol="MSFT", rows=[(day, 100, 100)], retry_after=None)
    report = {"as_of": day, "status": "ok", "forecasts": [{"status": "ok"}]}
    monkeypatch.setattr(daily, "session_day", lambda now: day)
    monkeypatch.setattr(tracker, "enabled", lambda: True)
    monkeypatch.setattr(
        daily.alpaca if personal else daily.feeds, "market", lambda s: snap
    )
    monkeypatch.setattr(daily.forecast, "report", lambda s: report)
    monkeypatch.setattr(tracker, "record", lambda s, r: {"status": "ok"})
    calls = []

    def rpc(operation, payload, *, daily):
        assert daily
        calls.append(operation)
        if operation == "claim":
            return {"symbol": "MSFT", "priority": 1, "personal": personal}
        return True

    monkeypatch.setattr(tracker, "rpc", rpc)
    monkeypatch.setattr(daily.groq, "report", lambda sym: {"status": "ok"})
    monkeypatch.setattr(tracker, "experiment", lambda *a: calls.append("pair"))
    assert daily.step() == {"state": "saved"}
    assert calls == ["claim", "pair", "complete"]
    snap.rows = [(date(2026, 12, 28), 100, 100)]
    assert daily.step() == {"state": "deferred"}
    assert calls[-1] == "claim"


def test_daily_layout():
    html = (api.ROOT / "index.html").read_text()
    main, lab = html.split('<details id="experiments">')
    for name in ("outlook", "scorecard", "brief", "groq"):
        assert f'id="{name}"' in lab and f'id="{name}"' not in main
    assert (
        main.index('id="entry"')
        < main.index('id="chart-title"')
        < main.index('id="company-facts"')
        < main.index('id="news"')
    )
