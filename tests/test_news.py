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


def test_syndicated_news_is_separate_and_cached(monkeypatch):
    from email.utils import format_datetime

    from stocklens import public_news

    calls = []

    def handle(req):
        assert req.url.host == "www.nasdaq.com"
        assert "APCA-API-KEY-ID" not in req.headers
        calls.append(req.url.params["symbol"])
        if calls[-1] == "SPY":
            return httpx.Response(200, text="<!DOCTYPE rss><rss/>")
        stamp = format_datetime(datetime.now(UTC) - timedelta(minutes=10))
        return httpx.Response(
            200,
            text=f"""<rss xmlns:n="http://nasdaq.com/reference/feeds/1.0"><channel>
        <item><title>Company profit drops</title><pubDate>{stamp}</pubDate>
        <n:tickers>MSFT,MSFT</n:tickers><link>javascript:alert(1)</link></item>
        <item><title>Unrelated item</title><pubDate>{stamp}</pubDate><n:tickers>OTHER</n:tickers></item>
        </channel></rss>""",
        )

    monkeypatch.setattr(public_news.public_data, "stock_page", lambda code: "")
    public_news._feed.cache_clear()
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        client = TestClient(app)
        for _ in range(2):
            result = client.get("/api/public-news/msft").json()
            assert not result["market"]["available"]
            (item,) = result["company"]["items"]
            assert item["focused"] and item["link"] is None
        assert calls == ["SPY", "MSFT"]
    public_news._feed.cache_clear()


def test_public_news_fallback_uses_eastern_dates_and_direct_mentions(monkeypatch):
    from stocklens import public_news

    page = """<title>MSFT - Microsoft Corp Stock Price</title>
    <table id="news-table" data-ticker="MSFT">
    <tr data-news-row><td>Today 09:30AM</td><td><a class="tab-link-news" href="/news/example">Microsoft beats forecasts</a></td></tr>
    <tr data-news-row><td>09:15AM</td><td><a class="tab-link-news" href="javascript:bad">Broad tech rally</a></td></tr>
    <tr data-news-row><td>Dec-20-26 06:00PM</td><td><a class="tab-link-news" href="/news/old">Old headlines</a></td></tr></table>"""
    monkeypatch.setattr(public_news.public_data, "_get", lambda *args: None)
    monkeypatch.setattr(public_news.public_data, "stock_page", lambda code: page)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return NOW

    monkeypatch.setattr(public_news, "datetime", Clock)
    result = public_news._feed("MSFT", -1)
    assert result["feed"] == "Finviz"
    first, second = result["items"]
    assert first["focused"] and first["link"] == "https://finviz.com/news/example"
    assert not second["focused"] and second["link"] is None
    assert not public_news._feed("SPY", -1)["available"]


def test_brief_selects_varied_focused_headlines_without_changing_tone():
    records = [
        item("Microsoft beats estimates and raises guidance"),
        item("Earnings climb on record demand for cloud services"),
        item("Company cuts guidance on weak demand"),
        item("Energy company announces a new plant"),
        item("Another stock tumbles", symbols=["TEST", "OTHER"]),
    ]
    result = news.analyze(records, ("TEST",), NOW)
    indexes = result["highlights"]
    assert len(set(indexes)) == 3
    selected = [result["items"][i] for i in indexes]
    assert all(row["focused"] for row in selected)
    assert {"Bearish", "Bullish"} <= {row["tone"] for row in selected}
    assert news.highlights([]) == []
    assert news.highlights(
        [{"focused": True, "title": "the", "tone": "Neutral"}] * 4
    ) == [0, 1, 2]
