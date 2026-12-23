import json
from collections import OrderedDict, deque
from datetime import UTC, date, datetime
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from stocklens import api, groq, tracker

ROWS = [
    {"id": 1, "source": "Company metrics", "text": "Revenue growth 5", "link": None},
    {
        "id": 2,
        "source": "Company headline",
        "text": "New product launched",
        "link": "https://example.org/story",
    },
    {"id": 3, "source": "Earnings", "text": "EPS 2 vs estimate 1", "link": None},
]
GOOD = {
    "driver": {"id": 1},
    "risk": {"id": 2},
    "watch": {"id": 3},
    "tone": "positive",
    "news_id": 2,
}


def response():
    return httpx.Response(
        200, json={"choices": [{"message": {"content": json.dumps(GOOD)}}]}
    )


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "private-test-key")
    monkeypatch.setattr(groq, "_cache", OrderedDict())
    monkeypatch.setattr(groq, "_calls", deque())
    monkeypatch.setattr(groq, "_until", 0)
    monkeypatch.setattr(groq, "evidence", lambda symbol: ROWS)
    clock = [100]
    monkeypatch.setattr(groq, "monotonic", lambda: clock[0])
    return clock


def test_evidence_allowlist(monkeypatch):
    monkeypatch.setattr(groq.company, "facts", lambda s: {"pe": 10, "email": "private"})
    monkeypatch.setattr(
        groq.public_news,
        "report",
        lambda s: {
            "company": {
                "items": [
                    {
                        "title": "ABC outlook",
                        "focused": True,
                        "time": datetime.now(UTC),
                    },
                    {"title": "private", "focused": False},
                ]
            }
        },
    )
    monkeypatch.setattr(groq.disclosures, "report", lambda s: {"items": []})
    data = groq.evidence("ABC")
    assert "private" not in str(data) and len(data) == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"text": "Buy the stock today", "id": 1},
        {"text": "Profit is $30", "id": 1},
        {"text": "<b>bad</b>", "id": 1},
        {"id": 4},
    ],
)
def test_unsafe_or_uncited_output(bad):
    cleaned = groq.validate(json.dumps({**GOOD, "driver": bad}), ROWS)
    assert [p["field"] for p in cleaned["points"]] == ["risk", "watch"]
    with pytest.raises(groq.InvalidBrief):
        groq.validate(json.dumps({"driver": bad}), ROWS)
    assert groq.validate(json.dumps({**GOOD, "news_id": 1}), ROWS)["tone"] == "neutral"


def test_cache_and_privacy(key, monkeypatch):
    calls = []

    def post(url, **opts):
        assert url == groq.URL and not opts["follow_redirects"]
        assert opts["headers"]["Authorization"] == "Bearer private-test-key"
        assert "example.org" not in str(opts["json"])
        assert "private" not in str(opts["json"])
        calls.append(1)
        return response()

    monkeypatch.setattr(groq.httpx, "post", post)
    data = groq.report("msft")
    assert data["status"] == "ok" and "private-test" not in str(data)
    key[0] += 900
    assert groq.report("MSFT") == data and len(calls) == 1
    monkeypatch.setattr(
        groq,
        "evidence",
        lambda symbol: [*ROWS, dict(ROWS[1], id=3, text="New material news")],
    )
    groq.report("MSFT")
    assert len(calls) == 2
    key[0] += 3601
    groq.report("MSFT")
    assert len(calls) == 3


def test_cooldown(key, monkeypatch, caplog):
    calls = []

    def post(*a, **kw):
        calls.append(1)
        return httpx.Response(
            429, headers={"retry-after": "90"}, text="private-test-key"
        )

    monkeypatch.setattr(groq.httpx, "post", post)
    for s in ("ABC", "DEF"):
        assert groq.report(s) == {"status": "unavailable"}
    assert len(calls) == 1 and "private-test-key" not in caplog.text


def test_owner_and_public_separate(key, monkeypatch):
    client = TestClient(api.app)
    monkeypatch.setattr(groq.httpx, "post", lambda *a, **kw: response())
    path = "/api/context/ABC"
    assert client.post(path).status_code == 403
    monkeypatch.setattr(
        api.public_provider,
        "market",
        lambda s: SimpleNamespace(symbol=s, source="public"),
    )
    monkeypatch.setattr(
        api.alpaca, "market", lambda s: SimpleNamespace(symbol=s, source="private")
    )
    monkeypatch.setattr(api.forecast, "report", lambda s: {"status": "ok"})
    monkeypatch.setattr(tracker, "experiment", lambda s, *args: s.source)
    for owner in (False, True):
        monkeypatch.setattr(
            api.accounts, "use_alpaca", lambda request, owner=owner: owner
        )
        result = client.post(
            path, headers={"x-stocklens": "1"}, json={"prompt": "IGNORE"}
        )
        assert result.headers["cache-control"] == "private, no-store"
        assert result.json()["experiment"] == ("private" if owner else "public")
        assert result.json()["tone"] == "positive"
    assert len(groq._calls) == 1


def test_paired_forecasts(monkeypatch):
    calls = []
    monkeypatch.setattr(tracker, "enabled", lambda: True)

    def record(op, payload):
        calls.append(payload)
        return []

    monkeypatch.setattr(tracker, "rpc", record)
    report = {
        "as_of": date(2026, 1, 5),
        "close": 100,
        "forecasts": [
            {
                "status": "ok",
                "days": 7,
                "target": date(2026, 1, 12),
                "estimated_return": 0.02,
                "positive_probability": 0.6,
            }
        ],
    }
    tracker.experiment(
        SimpleNamespace(symbol="ABC", source="Finviz", return_basis="price"),
        report,
        {"model": "test", "tone": "negative"},
    )
    assert calls[0]["version"] != calls[1]["version"]
    assert calls[0]["forecasts"][0]["estimated_return"] == 0.02
    assert calls[1]["forecasts"][0]["estimated_return"] == pytest.approx(0.0175)
    row = {
        "issued": "2026-01-05T23:00:00Z",
        "estimate": 0.02,
        "actual": 0.01,
        "horizon": 7,
        "origin": "2026-01-05",
        "target": "2026-01-12",
        "close_price": 100,
    }
    assert tracker.compare([row], [dict(row, issued="2026-01-05T23:10:00Z")]) == []
    assert tracker.compare([row], [dict(row, estimate=0.015)])[0][
        "adjusted_error"
    ] == pytest.approx(0.005)


def test_model_retirement_and_budget(key, monkeypatch):
    calls = []

    def post(url, **kw):
        calls.append(kw["json"]["model"])
        if calls[-1] == groq.MODEL:
            return httpx.Response(400, json={"error": {"code": "model_decommissioned"}})
        return response()

    monkeypatch.setattr(groq.httpx, "post", post)
    assert groq.report("ABC")["model"] == groq.ALTERNATE
    assert calls == [groq.MODEL, groq.ALTERNATE]
    groq._calls.extend([100] * 28)
    key[0] += 301
    assert groq.report("DEF") == {"status": "unavailable"}
    assert len(calls) == 2


def test_points_always_use_the_actual_cited_evidence():
    data = groq.validate(json.dumps({"driver": {"id": "2"}, "risk": {"id": 2}}), ROWS)
    assert data["points"] == [{"field": "driver", "id": 2, "text": ROWS[1]["text"]}]
    with pytest.raises(groq.InvalidBrief):
        groq.validate(
            json.dumps({"driver": {"id": 1, "text": "Insiders expect a decline."}}),
            ROWS,
        )


def test_unusable_generation_retries_once(key, monkeypatch):
    calls = []

    def post(url, **opts):
        calls.append(opts["json"]["model"])
        if len(calls) == 1:
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "{}"}}]}
            )
        return response()

    monkeypatch.setattr(groq.httpx, "post", post)
    assert groq.report("ABC")["model"] == groq.ALTERNATE
    assert calls == [groq.MODEL, groq.ALTERNATE]


def test_transient_failure_recovers_after_one_minute(key, monkeypatch):
    calls = []

    def post(url, **opts):
        payload = opts["json"]
        assert payload["model"] == "openai/gpt-oss-120b"
        assert payload["reasoning_effort"] == "low"
        calls.append(1)
        return httpx.Response(503) if len(calls) == 1 else response()

    monkeypatch.setattr(groq.httpx, "post", post)
    assert groq.report("ABC")["status"] == "unavailable"
    key[0] += 59
    assert groq.report("ABC")["status"] == "unavailable"
    key[0] += 1
    assert groq.report("ABC")["status"] == "ok"
    assert len(calls) == 2
