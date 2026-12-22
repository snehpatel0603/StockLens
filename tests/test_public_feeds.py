"""Default production provider paths, including outages and privacy boundaries."""

import httpx
import pytest
from fastapi.testclient import TestClient

from stocklens import feeds, public_data, yahoo
from stocklens.api import app


@pytest.fixture
def guest(monkeypatch):
    for key in ("TIINGO_API_KEY", "EODHD_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(feeds, "_recent", feeds.OrderedDict())
    monkeypatch.setattr(public_data, "_until", {})
    monkeypatch.setattr(public_data, "_directory", {})
    monkeypatch.setattr(public_data, "_refresh_at", 0)
    feeds._search.cache_clear()
    public_data._stock_page.cache_clear()
    yield TestClient(app)
    feeds._search.cache_clear()
    public_data._stock_page.cache_clear()


def test_public_directory_no_legacy_requests(guest, monkeypatch):
    calls = []

    def handler(req):
        assert req.url.host == "www.sec.gov"
        calls.append(req.url.host)
        return httpx.Response(
            200,
            json={
                "fields": ["cik", "name", "ticker", "exchange"],
                "data": [[1, "Microsoft", "MSFT", "Nasdaq"]],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        for query in ("microsoft", "Microsoft"):
            assert (
                guest.get("/api/search", params={"q": query}).json()[0]["symbol"]
                == "MSFT"
            )
        assert calls == ["www.sec.gov"]


def test_all_feeds_throttled(guest, monkeypatch):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(429, headers={"Retry-After": "80"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        for path in ("/api/quote/MSFT", "/api/dashboard/NVDA", "/api/research/JPM"):
            response = guest.get(path)
            assert response.status_code == 503
            assert response.headers["Retry-After"] == "80"
            assert "Yahoo" not in response.text
        assert calls == ["api.nasdaq.com", "finviz.com"]


def test_default_research_never_fetches_legacy_statements(guest, monkeypatch):
    from datetime import UTC, datetime

    from stocklens import sessions

    day = sessions.latest_close(datetime.now(UTC))
    calls = []

    def handler(req):
        calls.append(req.url.host)
        assert req.url.host == "api.nasdaq.com"
        return httpx.Response(
            200,
            json={
                "data": {
                    "symbol": "MSFT",
                    "totalRecords": 1,
                    "tradesTable": {
                        "rows": [{"date": day.strftime("%m/%d/%Y"), "close": "$101.25"}]
                    },
                }
            },
        )

    monkeypatch.setattr(public_data, "listings", dict)
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        for path in ("dashboard", "quote", "research"):
            report = guest.get(f"/api/{path}/MSFT").json()
            assert report["source"] == "Nasdaq" and report["last_close"] == 101.25
        assert report["valuation"] is None
        assert calls == ["api.nasdaq.com"]
