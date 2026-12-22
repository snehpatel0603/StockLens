from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from stocklens import alpaca, feeds, public_data, yahoo
from stocklens.api import app, check_feed

AUTH = ("owner", "test-personal-password-42")
PATH = "/personal/api/research/MSFT"


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2025, 1, 14, 21, 10, tzinfo=UTC).astimezone(tz)


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setenv("APCA_API_KEY_ID", "fake-id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "fake-secret")
    monkeypatch.setenv("STOCKLENS_PASSWORD", AUTH[1])
    monkeypatch.setattr(alpaca, "datetime", Clock)
    monkeypatch.setattr(alpaca, "_retry_at", 0)
    monkeypatch.setattr(public_data, "listings", dict)
    alpaca._snapshot.cache_clear()
    calls = []
    responses = []

    def handle(req):
        assert req.url.host == "data.alpaca.markets"
        assert req.method == "GET" and req.url.path == "/v2/stocks/bars"
        assert req.headers["APCA-API-SECRET-KEY"] == "fake-secret"
        assert req.headers["APCA-API-KEY-ID"] == "fake-id"
        assert "authorization" not in req.headers
        assert "fake" not in str(req.url)
        calls.append(req.url.params)
        return responses.pop(0)

    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        yield TestClient(app), calls, responses
    alpaca._snapshot.cache_clear()


def page(*bars, token=None):
    return httpx.Response(
        200,
        json={
            "bars": {
                "MSFT": [{"t": f"2025-01-{d}T05:00:00Z", "c": v} for d, v in bars]
            },
            "next_page_token": token,
        },
    )


def test_protected_and_separate(setup, monkeypatch):
    client, calls, responses = setup
    for path in [
        "/personal/",
        PATH,
        "/personal/api/search?q=test",
        "/personal/api/quote/MSFT",
    ]:
        assert client.get(path).status_code == 401
    assert client.get(PATH, auth=("owner", "wrong")).status_code == 401
    assert not calls
    assert client.get("/personal/", auth=AUTH).status_code == 200
    responses.extend(
        [page((10, 80), token="next"), page((13, 100), (14, 115)), page((13, 110))]
    )
    res = client.get(PATH, auth=AUTH)
    assert res.headers["cache-control"] == "private, no-store"
    report = res.json()
    assert report["source"] == "Alpaca SIP" and report["last_close"] == 110
    assert report["history"] == [["2025-01-10", 88], ["2025-01-13", 110]]
    assert calls[0]["end"].startswith("2025-01-13")
    assert calls[1]["page_token"] == "next" and calls[2]["adjustment"] == "raw"
    assert client.get(PATH, auth=AUTH).json() == report
    assert len(calls) == 3

    def unavailable(symbol):
        raise yahoo.ProviderError("public offline")

    monkeypatch.setattr(feeds, "market", unavailable)
    assert client.get("/api/research/MSFT", auth=AUTH).status_code == 502
    assert client.get(PATH).status_code == 401


def test_fallback_and_logging(setup, caplog):
    client, calls, responses = setup
    responses.extend([httpx.Response(403), page((13, 101)), page((13, 101))])
    caplog.set_level("INFO", logger="uvicorn.error")
    check_feed()
    assert "Personal feed verified (Alpaca IEX)" in caplog.text
    assert "fake-secret" not in caplog.text
    assert client.get(PATH, auth=AUTH).json()["source"] == "Alpaca IEX"
    assert [c["feed"] for c in calls] == ["sip", "iex", "iex"]


@pytest.mark.parametrize(
    "error",
    [
        page((13, 0)),
        page((13, 12), (13, 13)),
        page((12, 120)),
        httpx.Response(401, text="fake-secret"),
        httpx.Response(200, json={"bars": {"BAD": []}}),
    ],
)
def test_fail_closed(setup, error):
    client, _, responses = setup
    responses.append(error)
    res = client.get(PATH, auth=AUTH)
    assert res.status_code == 502 and "fake-secret" not in res.text


def test_throttle(setup):
    client, calls, responses = setup
    responses.append(httpx.Response(429))
    for _ in range(2):
        assert client.get(PATH, auth=AUTH).status_code == 429
    assert len(calls) == 1


def test_intraday_trade_is_display_only(setup, monkeypatch):
    class OpenClock(Clock):
        @classmethod
        def now(cls, tz=None):
            return cls(2025, 1, 14, 16, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(alpaca, "datetime", OpenClock)
    client, _calls, responses = setup
    responses.extend([page((10, 80), (13, 100)), page((13, 110))])
    alpaca.market("MSFT")
    alpaca._trades.cache_clear()

    def trade(req):
        assert req.url.path == "/v2/stocks/trades/latest"
        assert req.url.params["feed"] == "iex"
        return httpx.Response(
            200, json={"trades": {"MSFT": {"p": 121, "t": "2025-01-14T15:59:00Z"}}}
        )

    with httpx.Client(transport=httpx.MockTransport(trade)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        quote = client.get("/personal/api/quote/MSFT", auth=AUTH).json()
        assert quote["quote"]["price"] == 121
        assert quote["session_return"] == pytest.approx(0.1)
        report = client.get(PATH, auth=AUTH).json()
        assert report["history"][-1] == ["2025-01-13", 110]
        assert report["last_close"] == 110
    alpaca._trades.cache_clear()


def test_live_batch_uses_iex_and_filters_bad_trades(setup, monkeypatch):
    client, _, _ = setup

    class MarketClock(Clock):
        @classmethod
        def now(cls, tz=None):
            return cls(2025, 1, 14, 16, tzinfo=UTC).astimezone(tz)

    path = "/personal/api/live?symbols=MSFT,BRK-B,XYZ"
    assert client.get(path).status_code == 401
    assert client.get(path, auth=AUTH).json() == {"open": False, "trades": {}}
    monkeypatch.setattr(alpaca, "datetime", MarketClock)

    def trade(req):
        assert req.url.params["feed"] == "iex"
        assert req.url.params["symbols"] == "BRK.B,MSFT,XYZ"
        return httpx.Response(
            200,
            json={
                "trades": {
                    "MSFT": {"p": 121, "t": "2025-01-13T15:59:00Z"},
                    "BRK.B": {"p": 480, "t": "2025-01-14T15:59:59.123456789Z"},
                    "XYZ": {"p": 55, "t": "2025-01-14T16:00:01Z"},
                }
            },
        )

    with httpx.Client(transport=httpx.MockTransport(trade)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        data = client.get(path, auth=AUTH).json()
        assert data["open"] and data["previous"] == "2025-01-13"
        assert list(data["trades"]) == ["BRK-B"]
        assert data["trades"]["BRK-B"]["price"] == 480
    alpaca._trades.cache_clear()


def test_intraday_excludes_unfinished_minutes(setup, monkeypatch):
    from datetime import date

    def bars(req):
        assert req.url.params["timeframe"] == "1Min"
        assert req.url.params["feed"] == "iex"
        assert req.url.params["symbols"] == "MSFT"
        return httpx.Response(
            200,
            json={
                "bars": {
                    "MSFT": [
                        {"t": "2025-01-14T13:59:00Z", "c": 94},
                        {"t": "2025-01-14T14:30:00Z", "c": 101},
                        {"t": "2025-01-14T14:31:00Z", "c": 102},
                    ]
                }
            },
        )

    with httpx.Client(transport=httpx.MockTransport(bars)) as http:
        monkeypatch.setattr(yahoo, "HTTP", http)
        end = datetime(2025, 1, 14, 14, 31, tzinfo=UTC)
        assert alpaca._minutes(
            "MSFT", date(2025, 1, 14), int(end.timestamp() // 60)
        ) == [(end, 101)]
    alpaca._minutes.cache_clear()
