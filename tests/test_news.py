from datetime import UTC, datetime, timedelta

import httpx
from fastapi.testclient import TestClient

from stocklens import accounts, news, sentiment, yahoo
from stocklens.api import app

NOW = datetime(2026, 12, 22, 15, tzinfo=UTC)


def item(title, **fields):
    return {
        "headline": title,
        "created_at": NOW.isoformat(),
        "symbols": ["TEST"],
        "url": "https://example.org/1",
        **fields,
    }


def test_headlines():
    bad = "Company cuts guidance on weak demand"
    assert sentiment.classify(bad) == "Bearish"
    assert (
        sentiment.classify("Microsoft beats estimates and raises guidance") == "Bullish"
    )
    records = [
        item(bad),
        item(bad + "!"),
        item(bad, symbols=["OTHER"]),
        item("Shares plunge after revenue misses estimates", url="javascript:alert(1)"),
        item("Stocks drop on recession fears", symbols=["TEST", "OTHER"]),
        item("Future", created_at=(NOW + timedelta(minutes=1)).isoformat()),
        item("Old", created_at=(NOW - timedelta(hours=25)).isoformat()),
        None,
        {},
    ]
    result = news.analyze(records, ("TEST",), NOW)
    assert result["pause"] and result["negative"] == 2
    assert len(result["items"]) == 3 and result["items"][1]["link"] is None
    assert not news.analyze(records[3:], ("TEST",), NOW)["pause"]


def test_personal_news(monkeypatch):
    monkeypatch.setenv("STOCKLENS_PASSWORD", "private-test-password-only")
    monkeypatch.setenv("APCA_API_KEY_ID", "id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret")
    monkeypatch.setenv("STOCKLENS_ALPACA_USER_ID", "owner")
    client = TestClient(app)
    calls = []

    def feed(req):
        calls.append(req)
        assert req.url.host == "data.alpaca.markets"
        assert req.url.path == "/v1beta1/news"
        assert req.headers["APCA-API-SECRET-KEY"] == "secret"
        assert req.url.params["include_content"] == "false"
        if req.url.params["symbols"] == "QQQ,SPY":
            return httpx.Response(403, text="secret")
        return httpx.Response(200, json={"news": []})

    news._get.cache_clear()
    path = "/api/news/MSFT"
    with httpx.Client(transport=httpx.MockTransport(feed)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        assert client.get(path).status_code == 403
        assert client.get("/personal" + path).status_code == 401
        client.cookies.set(accounts.COOKIE, "other")
        monkeypatch.setattr(
            accounts,
            "call",
            lambda *a, **kw: {"id": "other", "email_confirmed_at": "yes"},
        )
        assert client.get(path).status_code == 403
        assert not calls
        monkeypatch.setattr(
            accounts,
            "call",
            lambda *a, **kw: {"id": "owner", "email_confirmed_at": "yes"},
        )
        for _ in range(2):
            res = client.get(path)
            assert res.headers["cache-control"] == "private, no-store"
            assert res.json()["company"]["available"]
            assert not res.json()["market"]["available"]
            assert "secret" not in res.text
        assert len(calls) == 2
    news._get.cache_clear()
