"""Offline HTTP boundaries. All upstream responses are generated in memory."""

import sqlite3
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from stocklens import api, feeds, public_data, research, yahoo
from stocklens.api import app

NOW = datetime(2025, 1, 14, 17, tzinfo=UTC)  # midday in New York
SCENARIO = {
    "fcfe_per_share": 4.0,
    "growth": 0.05,
    "cost_of_equity": 0.10,
    "terminal_growth": 0.02,
}


class FrozenClock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz)


def stamp(day):
    return int(datetime(2025, 1, day, 14, 30, tzinfo=UTC).timestamp())


def chart(ticker="NEW"):
    return {
        "meta": {
            "symbol": ticker,
            "dataGranularity": "1d",
            "currency": "USD",
            "instrumentType": "EQUITY",
            "exchangeName": "NYQ",
            "exchangeTimezoneName": "America/New_York",
            "longName": "New Company",
            "regularMarketPrice": 130,
            "regularMarketTime": stamp(14),
        },
        # Jan 9 was a national day of mourning. Jan 8 is a bad bar.
        "timestamp": [stamp(d) for d in (6, 7, 8, 10, 13, 14)],
        "indicators": {
            "quote": [{"close": [200, 160, None, 100, 110, 130]}],
            "adjclose": [{"adjclose": [150, 120, 90, 98, 100, 125]}],
        },
        "events": {"dividends": {"p": {"date": stamp(10), "amount": 2.0}}},
    }


def as_chart(item):
    return httpx.Response(200, json={"chart": {"result": [item], "error": None}})


@pytest.fixture
def upstream(monkeypatch):
    # Exercise the legacy adapter contract explicitly, independent of the web default.
    monkeypatch.setattr(api, "public_provider", yahoo)

    # A queue makes an unexpected second fetch or fallback fail immediately.
    monkeypatch.delenv("TIINGO_API_KEY", raising=False)
    monkeypatch.delenv("EODHD_API_TOKEN", raising=False)
    monkeypatch.setattr(public_data, "_until", {})
    monkeypatch.setattr(public_data, "_directory", {})
    monkeypatch.setattr(public_data, "_refresh_at", 0)
    public_data._stock_page.cache_clear()
    responses = []
    requests = []

    def handle(request):
        if request.url.host in {
            "finviz.com",
            "www.sec.gov",
            "api.nasdaq.com",
            "www.nasdaqtrader.com",
        }:
            return httpx.Response(503)
        assert request.url.host in {
            "query1.finance.yahoo.com",
            "query2.finance.yahoo.com",
        }
        requests.append(request)
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def reject_db(*args, **kwargs):
        pytest.fail("Online mode must not read a local price database")

    monkeypatch.setattr(sqlite3, "connect", reject_db)
    monkeypatch.setattr(yahoo, "datetime", FrozenClock)
    monkeypatch.setattr(yahoo, "monotonic", lambda: 10000)
    monkeypatch.setattr(yahoo, "_until", {})
    monkeypatch.setattr(yahoo, "_recent", yahoo.OrderedDict())
    caches = (yahoo._statements, yahoo._search, research._fit)
    for f in caches:
        f.cache_clear()
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        try:
            yield TestClient(app), responses, requests
        finally:
            for f in caches:
                f.cache_clear()


def test_name_search_restricts_quotes_and_caches(upstream):
    client, responses, requests = upstream
    valid = {
        "symbol": "NEW",
        "quoteType": "EQUITY",
        "exchange": "NYQ",
        "longname": "New Company",
    }
    responses.append(
        httpx.Response(
            200,
            json={
                "quotes": [
                    valid,
                    valid | {"quoteType": "ETF"},
                    valid | {"exchange": "LSE"},
                    None,
                ]
            },
        )
    )
    for _ in range(2):
        assert client.get("/api/search", params={"q": "New Company"}).json() == [
            {"symbol": "NEW", "name": "New Company", "exchange": "NYQ"}
        ]
    assert len(requests) == 1
    assert requests[0].url.params["q"] == "new company"


def test_quote_and_report_use_same_snapshot_without_mixing_partial_bars(upstream):
    client, responses, requests = upstream
    responses.extend([as_chart(chart("BRK-B")), httpx.Response(503)])
    quote = client.get("/api/quote/brk.b").json()
    assert quote["symbol"] == "BRK-B"
    assert quote["quote"]["price"] == 130
    assert quote["as_of"] == "2025-01-13"
    assert quote["last_close"] == 110
    assert "closes" not in quote
    screened = client.get("/api/quote/brk.b?screen=true").json()
    assert screened["closes"] == [200, 160, 100, 110]
    assert screened["quality"]["contiguous_rows"] == 2
    result = client.get("/api/research/BRK-B?horizon=63&risk_free_rate=0.03").json()
    assert result["history"] == [
        ["2025-01-06", 200],
        ["2025-01-07", 160],
        ["2025-01-10", 100],
        ["2025-01-13", 110],
    ]
    quality = result["quality"]
    assert quality["missing_sample"] == ["2025-01-08"]
    assert quality["invalid_bars"] == 1
    assert quality["dividends"] == 1
    assert quality["contiguous_rows"] == 2
    assert quality["analysis_start"] == "2025-01-10"
    assert quality["stale_sessions"] == 0
    assert result["drawdown"] == 0  # earlier peak excluded by gap
    assert result["risk"]["observations"] == 1
    assert result["risk"]["risk_free_rate"] == 0.03
    assert result["simulation"]["horizon"] == 63
    assert result["model"]["status"] == "insufficient_history"
    assert result["valuation"] is None
    assert result["fundamentals"]["status"] == "unavailable"
    assert len(requests) == 2
    assert requests[0].url.path.endswith("/chart/BRK-B")
    assert requests[0].url.params["includeAdjustedClose"] == "true"
    assert requests[0].url.params["interval"] == "1d"
    assert requests[1].url.path.endswith("/timeseries/BRK-B")


def test_stale_session_and_valuation_close_guard(upstream):
    client, responses, requests = upstream
    item = chart()
    item["indicators"]["adjclose"][0]["adjclose"][-2] = None
    item["meta"]["regularMarketTime"] = stamp(15)
    responses.extend(
        [as_chart(item), httpx.Response(200, json={"timeseries": {"result": []}})]
    )
    report = client.get("/api/research/NEW").json()
    assert report["quality"]["stale_sessions"] == 1
    assert report["quote"] is None
    assert report["as_of"] == "2025-01-10"
    assert (
        client.post("/api/valuation/NEW?as_of=2025-01-13", json=SCENARIO).status_code
        == 409
    )
    scenario = client.post("/api/valuation/NEW?as_of=2025-01-10", json=SCENARIO).json()
    assert scenario["last_close"] == 100
    assert 0 < scenario["entry_low"] < scenario["entry_high"] < scenario["fair_value"]
    assert len(requests) == 2


def test_first_day_listing_has_quote_but_no_completed_history(upstream):
    client, responses, requests = upstream
    item = chart()
    item["timestamp"] = [stamp(14)]
    item["indicators"] = {"quote": [{"close": [123]}]}
    responses.append(as_chart(item))
    result = client.get("/api/research/NEW").json()
    assert result["status"] == "awaiting_close"
    assert result["quote"]["price"] == 130
    assert result["last_close"] is None
    assert "model" not in result
    assert client.post("/api/valuation/NEW", json=SCENARIO).status_code == 409
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (httpx.Response(404), 404),
        (httpx.Response(503), 502),
        (httpx.ReadTimeout("upstream timed out"), 502),
        (httpx.Response(200, text="unreadable"), 502),
        (
            httpx.Response(
                200, json={"chart": {"result": None, "error": {"code": "Not Found"}}}
            ),
            404,
        ),
    ],
)
def test_failure_no_fixture_fallback_and_can_retry(upstream, error, expected):
    client, responses, requests = upstream
    responses.extend([error, as_chart(chart())])
    failed = client.get("/api/quote/NEW")
    assert failed.status_code == expected
    assert "detail" in failed.json()
    assert client.get("/api/quote/NEW").json()["last_close"] == 110
    assert len(requests) == 2


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"symbol": "OTHER"}, 502),
        ({"exchangeName": "LSE"}, 422),
        ({"currency": "EUR"}, 422),
        ({"instrumentType": "ETF"}, 422),
        ({"dataGranularity": "1wk"}, 502),
    ],
)
def test_refuse_wrong_security_and_currency(upstream, change, expected):
    client, responses, _ = upstream
    item = chart()
    item["meta"].update(change)
    responses.append(as_chart(item))
    assert client.get("/api/research/NEW").status_code == expected


@pytest.mark.parametrize(
    "issue", ["duplicate", "mismatch", "missing_adjusted", "weekend"]
)
def test_malformed_or_non_session_history(upstream, issue):
    client, responses, _ = upstream
    item = chart()
    if issue == "duplicate":
        item["timestamp"][1] = stamp(6)
    if issue == "mismatch":
        item["timestamp"].pop()
    if issue == "missing_adjusted":
        del item["indicators"]["adjclose"]
    if issue == "weekend":
        item["timestamp"][0] = stamp(5)
    responses.append(as_chart(item))
    assert client.get("/api/research/NEW").status_code == 502


def test_validate_before_fetch(upstream):
    client, _, requests = upstream
    for path in (
        "/api/search?q=%20",
        "/api/search",
        "/api/quote/INVALID!",
        "/api/research/NEW?horizon=0",
        "/api/research/NEW?horizon=2521",
        "/api/research/NEW?risk_free_rate=1",
    ):
        assert client.get(path).status_code == 422
    assert not requests


def test_adjusted_revision_invalidates_fit_but_not_annual_statements(
    upstream, monkeypatch
):
    from exchange_calendars.exchange_calendar_xnys import XNYSExchangeCalendar

    client, responses, requests = upstream
    item = chart()
    cal = XNYSExchangeCalendar(start="2024-01-02", end="2025-01-13")
    item["timestamp"] = [int(t.timestamp()) for t in cal.schedule.open]
    # Price is flat, but total return includes distributions.
    count = len(item["timestamp"])
    item["indicators"]["quote"][0]["close"] = [110] * count
    adjusted = [100 + 10 * i / (count - 1) for i in range(count)]
    item["indicators"]["adjclose"][0]["adjclose"] = adjusted
    values = {
        "annualOrdinarySharesNumber": 20,
        "annualFreeCashFlow": 100,
        "annualNetIssuancePaymentsOfDebt": -20,
    }
    rows = [
        {
            "meta": {"symbol": ["NEW"]},
            key: [
                {
                    "asOfDate": "2024-09-30",
                    "periodType": "12M",
                    "currencyCode": "USD",
                    "reportedValue": {"raw": value},
                }
            ],
        }
        for key, value in values.items()
    ]
    responses.extend(
        [as_chart(item), httpx.Response(200, json={"timeseries": {"result": rows}})]
    )
    fitted = []

    def fit(prices, *, days, horizon):
        fitted.append((horizon, prices))
        return {"status": "stub"}

    monkeypatch.setattr(research.model, "evaluate", fit)
    report = client.get("/api/research/NEW").json()
    assert report["annualized"]["1"] > 0
    assert report["annualized"]["2"] is None
    assert report["simulation"]["status"] == "ok"
    assert report["risk"]["observations"] == count - 1
    assert report["valuation"]["last_close"] == 110
    assert report["valuation"]["assumptions"]["fcfe_per_share"] == 4
    assert (
        client.get("/api/research/NEW?horizon=63").json()["snapshot_id"]
        == report["snapshot_id"]
    )
    assert fitted == [(21, tuple(adjusted)), (5, tuple(adjusted))]
    # Cross a chart cache boundary but stay within the hour's fundamentals TTL.
    monkeypatch.setattr(yahoo, "monotonic", lambda: 10301)
    adjusted[40] -= 0.1
    responses.append(as_chart(item))
    revised = client.get("/api/research/NEW").json()
    assert revised["snapshot_id"] != report["snapshot_id"]
    assert revised["as_of"] == report["as_of"]
    assert len(fitted) == 4 and fitted[-1] == (5, tuple(adjusted))
    assert len(requests) == 3


def test_cooldown_and_retry(upstream, monkeypatch):
    client, responses, requests = upstream
    responses.extend(
        [httpx.Response(429, headers={"Retry-After": "90"}), as_chart(chart())]
    )
    failed = client.get("/api/quote/NEW")
    assert failed.status_code == 429 and failed.headers["retry-after"] == "90"
    monkeypatch.setattr(yahoo, "monotonic", lambda: 10060)
    assert client.get("/api/quote/OTHER").headers["retry-after"] == "30"
    assert len(requests) == 1
    monkeypatch.setattr(yahoo, "monotonic", lambda: 10091)
    assert client.get("/api/quote/NEW").status_code == 200


def test_recent_quote_is_marked_and_expires(upstream, monkeypatch):
    client, responses, requests = upstream
    responses.extend(
        [as_chart(chart()), httpx.Response(429, headers={"Retry-After": "4000"})]
    )
    first = client.get("/api/quote/NEW").json()
    monkeypatch.setattr(yahoo, "monotonic", lambda: 10301)
    cached = client.get("/api/quote/NEW").json()
    assert cached == {**first, "retry_after": 4000}
    assert client.get("/api/quote/OTHER").status_code == 429
    monkeypatch.setattr(yahoo, "monotonic", lambda: 13601)
    assert client.get("/api/quote/NEW").status_code == 429
    assert len(requests) == 2


def test_backup_chain_uses_one_price_basis(upstream, monkeypatch):
    from stocklens import backup

    monkeypatch.setattr(backup, "_cooldowns", {})
    monkeypatch.setenv("TIINGO_API_KEY", "test1")
    monkeypatch.setenv("EODHD_API_TOKEN", "test2")
    client, responses, requests = upstream
    responses.append(httpx.Response(429))
    calls = []

    def fake(provider, key, path, params):
        calls.append(provider)
        if provider == "Tiingo":
            return [{"date": "2025-01-10", "close": 200, "adjClose": None}]
        return [
            {"date": "2025-01-10", "close": 200, "adjusted_close": 100},
            {"date": "2025-01-13", "close": 110, "adjusted_close": 110},
        ]

    monkeypatch.setattr(backup, "_get", fake)
    report = client.get("/api/research/NEW").json()
    assert calls == ["Tiingo", "EODHD"]
    assert report["source"] == "EODHD" and report["history"][0][1] == pytest.approx(100)
    assert report["valuation"] is None and report["quote"] is None
    assert len(requests) == 1


def test_tiingo_http_and_cooldown(upstream, monkeypatch):
    from stocklens import backup

    monkeypatch.setattr(backup, "_cooldowns", {})
    monkeypatch.setenv("TIINGO_API_KEY", "test1")
    requests = []

    def handle(request):
        requests.append(request)
        if request.url.host == "query1.finance.yahoo.com":
            return httpx.Response(429)
        assert request.url.host == "api.tiingo.com"
        assert request.headers["Authorization"] == "Token test1"
        return httpx.Response(
            200, json=[{"date": "2025-01-13T00:00:00Z", "close": 101, "adjClose": 101}]
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        for ticker in ("ABC", "XYZ"):
            r = upstream[0].get("/api/quote/" + ticker).json()
            assert r["source"] == "Tiingo" and r["as_of"] == "2025-01-13"
    assert len(requests) == 3


def nasdaq(bars, symbol="NEW"):
    return {
        "data": {
            "symbol": symbol,
            "totalRecords": len(bars),
            "tradesTable": {
                "rows": [{"date": day, "close": price} for day, price in bars]
            },
        }
    }


def test_keyless_search_and_research_during_yahoo_cooldown(upstream, monkeypatch):
    calls = []

    def handle(request):
        host = request.url.host
        calls.append(host)
        if host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
            return httpx.Response(429)
        if host == "www.sec.gov":
            return httpx.Response(
                200,
                json={
                    "fields": ["cik", "name", "ticker", "exchange"],
                    "data": [
                        [1, "New Inc.", "NEW-B", "NYSE"],
                        [2, "New OTC", "OFF", "OTC"],
                        None,
                    ],
                },
            )
        assert host == "api.nasdaq.com"
        assert request.url.path == "/api/quote/NEW.B/historical"
        assert request.url.params["todate"] == "2025-01-13"
        assert request.url.params["assetclass"] == "stocks"
        return httpx.Response(
            200,
            json=nasdaq(
                [
                    ("01/14/2025", "$1,500"),
                    ("01/13/2025", "$1,210.50"),
                    ("01/10/2025", "$1,200"),
                ],
                "NEW/B",
            ),
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        client = upstream[0]
        for q in ("New", "NEW.B"):
            result = client.get("/api/search", params={"q": q}).json()
            assert result == [
                {
                    "name": "New Inc.",
                    "symbol": "NEW-B",
                    "exchange": "NYSE",
                    "source": "SEC",
                }
            ]
        report = client.get("/api/research/NEW-B").json()
        assert report["name"] == "New Inc."
        assert report["source"] == "Nasdaq" and report["return_basis"] == "price"
        assert report["history"] == [["2025-01-10", 1200], ["2025-01-13", 1210.5]]
        assert report["quote"] is report["valuation"] is None
        assert report["annualized"]["1"] is None
        assert report["model"]["status"] == "insufficient_history"
        assert client.get("/api/quote/NEW.B").json()["last_close"] == 1210.5
        assert calls == [
            "query2.finance.yahoo.com",
            "www.sec.gov",
            "query1.finance.yahoo.com",
            "api.nasdaq.com",
        ]


@pytest.mark.parametrize(
    "data",
    [
        None,
        {"data": None},
        nasdaq([]),
        nasdaq([("01/13/2025", "$100")], "OTHER"),
        nasdaq([("01/13/2025", "$1,00")]),
        nasdaq([("01/13/2025", "$0")]),
        nasdaq([("01/13/2025", "$100"), ("01/13/2025", "$101")]),
        nasdaq([("01/01/2025", "$100")]),
        nasdaq([("12/23/2024", "$100")]),
        nasdaq([("01/14/2025", "$100")]),
    ],
)
def test_keyless_rejects_invalid_data(upstream, monkeypatch, data):
    monkeypatch.setattr(public_data, "_get", lambda *args: data)
    assert public_data.market("NEW", NOW) is None


def test_nasdaq_cooldown_does_not_retry_or_mask_yahoo_error(upstream, monkeypatch):
    calls = []

    def handle(request):
        calls.append(request.url.host)
        return httpx.Response(429, headers={"Retry-After": "37"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        for ticker in ("XYZ", "ABC"):
            res = upstream[0].get("/api/quote/" + ticker)
            assert res.status_code == 429
            assert res.headers["retry-after"] == "37"
        assert calls == ["query1.finance.yahoo.com", "api.nasdaq.com", "finviz.com"]


def test_trader_search_when_sec_unavailable(upstream, monkeypatch, caplog):
    calls = []

    def handle(request):
        calls.append(request.url.host)
        if request.url.host == "www.sec.gov":
            return httpx.Response(403, text="private response text")
        assert request.url.host == "www.nasdaqtrader.com"
        return httpx.Response(
            200,
            text="""Nasdaq Traded|Symbol|Security Name|Listing Exchange|Market Category|ETF|Round Lot Size|Test Issue|Financial Status
Y|NEW.B|New Inc. Common Stock|N| |N|100|N|
Y|NO|New Test Common Stock|Q|Q|N|100|Y|N
Y|OFF|New Fund Common Stock|Q|Q|Y|100|N|N
Y|NEWX|New Inc. Class A Warrants|Q|Q|N|100|N|N
""",
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        for query in ("New", "NEW.B"):
            assert public_data.search(query) == [
                {
                    "symbol": "NEW-B",
                    "name": "New Inc. Common Stock",
                    "exchange": "NYSE",
                    "source": "Nasdaq Trader",
                }
            ]
    assert calls == ["www.sec.gov", "www.nasdaqtrader.com"]
    assert "SEC returned HTTP 403" in caplog.text
    assert "private response text" not in caplog.text


def test_demo_only_for_provider_supported_equities(upstream, monkeypatch):
    from stocklens import backup

    for ticker in ("AAPL", "AMZN", "TSLA"):
        assert list(backup.providers(ticker)) == [("EODHD", "demo")]
    assert not list(backup.providers("MSFT"))
    monkeypatch.setenv("EODHD_API_TOKEN", "private-test")
    assert list(backup.providers("AMZN")) == [("EODHD", "private-test")]


def test_host_denial_cools_down_only_the_rejected_feed(upstream, monkeypatch):
    calls = []
    clock = [100]
    monkeypatch.setattr(public_data, "monotonic", lambda: clock[0])

    def handle(request):
        calls.append(request.url.host)
        if request.url.host == "query1.finance.yahoo.com":
            return httpx.Response(429, headers={"Retry-After": "60"})
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        for ticker in ("XYZ", "ABC"):
            response = upstream[0].get("/api/research/" + ticker)
            assert response.status_code == 429
            assert "no backup returned usable prices" in response.json()["detail"]
            assert response.headers["retry-after"] == "60"
        assert calls == ["query1.finance.yahoo.com", "api.nasdaq.com", "finviz.com"]
        assert "SEC" not in public_data._until
        clock[0] += 901
        assert public_data.market("XYZ", NOW) is None
        assert calls.count("api.nasdaq.com") == 2


def test_guest_dashboard_without_yahoo_or_nasdaq(monkeypatch):
    import json

    monkeypatch.delenv("TIINGO_API_KEY", raising=False)
    monkeypatch.delenv("EODHD_API_TOKEN", raising=False)
    monkeypatch.setattr(feeds, "datetime", FrozenClock)
    monkeypatch.setattr(feeds, "_recent", feeds.OrderedDict())
    monkeypatch.setattr(public_data, "_until", {})
    public_data._stock_page.cache_clear()
    calls = []

    def handle(req):
        calls.append(req.url.host)
        if req.url.host == "finviz.com":
            assert req.url.params["t"] == "MSFT"
            chart = {
                "ticker": "MSFT",
                "instrument": "stock",
                "timeframe": "d",
                "date": [stamp(10), stamp(13), stamp(14)],
                "close": [95, 100, 102],
                "lastTime": stamp(14),
                "lastDate": 20250114,
            }
            return httpx.Response(200, text="var data = " + json.dumps(chart) + ";")
        assert req.url.host == "api.nasdaq.com"
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        client = TestClient(app)
        result = client.get("/api/dashboard/MSFT").json()
        assert result["source"] == "Finviz" and result["return_basis"] == "price"
        assert result["history"] == [["2025-01-10", 95], ["2025-01-13", 100]]
        assert result["quote"]["price"] == 102 and result["minutes"] == []
        assert client.get("/api/quote/MSFT").status_code == 200
        assert calls == ["api.nasdaq.com", "finviz.com"]
    public_data._stock_page.cache_clear()


@pytest.mark.parametrize(
    "override",
    [
        {"ticker": "OTHER"},
        {"close": [0, 2]},
        {"close": [10]},
        {"date": [stamp(13)] * 2},
        {"date": [stamp(1), stamp(2)], "lastDate": 20250102},
        {"instrument": "crypto"},
        {"date": [stamp(13), stamp(15)]},
        {"timeframe": "w"},
    ],
)
def test_reject_unusable_delayed_chart(monkeypatch, override):
    import json

    chart = {
        "ticker": "MSFT",
        "instrument": "stock",
        "timeframe": "d",
        "date": [stamp(10), stamp(13)],
        "close": [95, 100],
        "lastDate": 20250113,
        **override,
    }
    monkeypatch.setattr(
        public_data, "stock_page", lambda symbol: "var data=" + json.dumps(chart)
    )
    assert public_data.delayed_market("MSFT", NOW) is None


def test_research_budget_isolated_by_peer_and_resets(monkeypatch):
    from stocklens import api

    monkeypatch.setattr(api, "_budgets", api.OrderedDict())
    assert not any(api.over_budget("first", 1) for _ in range(120))
    assert api.over_budget("first", 5)
    assert not api.over_budget("second", 5)
    assert not api.over_budget("first", 61)
