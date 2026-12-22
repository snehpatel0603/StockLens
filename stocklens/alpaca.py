"""Personal, read-only daily data. No account, order or trading requests."""

import os
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from threading import Lock
from time import monotonic

import httpx

from . import public_data, sessions, yahoo

URL = "https://data.alpaca.markets/v2/stocks/bars"
_gate = Lock()
_retry_at = 0


class FeedDenied(Exception):
    pass


def _bars(code, start, end, feed, adjustment):
    global _retry_at
    params = {
        "symbols": code,
        "timeframe": "1Day",
        "start": datetime.combine(start, time.min, yahoo.NY).isoformat(),
        "end": min(
            datetime.combine(end, time(16), yahoo.NY),
            datetime.now(UTC) - timedelta(minutes=20),
        ).isoformat(),
        "feed": feed,
        "adjustment": adjustment,
        "sort": "asc",
        "limit": 10000,
    }
    headers = _headers()
    rows = []
    # Eleven years of daily bars fit in one page, allow smaller upstream pages.
    for _ in range(10):
        r = yahoo.HTTP.get(URL, params=params, headers=headers, follow_redirects=False)
        if r.status_code == 403:
            raise FeedDenied
        if r.status_code == 401:
            raise yahoo.ProviderError(
                "Alpaca rejected the credentials. Check both paper keys in Render."
            )
        if r.status_code == 429:
            _retry_at = monotonic() + yahoo._retry_seconds(r.headers.get("Retry-After"))
            raise yahoo.ProviderError(
                "Alpaca is rate limiting data requests. Try later.", 429
            )
        r.raise_for_status()
        page = r.json()
        bars = page["bars"] or {}
        if not isinstance(bars, dict) or set(bars) - {code}:
            raise ValueError("Unexpected security")
        for bar in bars.get(code, []):
            ts = datetime.fromisoformat(bar["t"])
            if ts.tzinfo is None:
                raise ValueError("Missing timezone")
            day = ts.astimezone(yahoo.NY).date()
            if day > end:
                continue
            if (
                day < start
                or not yahoo._positive(bar["c"])
                or (rows and rows[-1][0] >= day)
            ):
                raise ValueError("Invalid price history")
            rows.append((day, float(bar["c"])))
        token = page.get("next_page_token")
        if not token:
            return rows
        if not isinstance(token, str) or token == params.get("page_token"):
            raise ValueError("Invalid pagination")
        params["page_token"] = token
    raise ValueError("Incomplete daily history")


def market(symbol):
    symbol = yahoo.normalize(symbol)
    if not all(
        os.getenv(key, "").strip() for key in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")
    ):
        raise yahoo.ProviderError("Set both Alpaca paper API keys in Render.", 503)
    with _gate:
        return _snapshot(symbol, int(monotonic() // 300))


@lru_cache(maxsize=32)
def _snapshot(symbol, bucket):
    if monotonic() < _retry_at:
        raise yahoo.ProviderError("Alpaca is rate limiting requests. Try later.", 429)
    now = datetime.now(UTC)
    cutoff = now - timedelta(minutes=20)
    end = sessions.latest_close(cutoff)
    start = max(date(2016, 1, 1), end - timedelta(days=4018))
    code = symbol.replace("-", ".")
    try:
        for feed in ("sip", "iex"):
            try:
                adjusted = _bars(code, start, end, feed, "all")
                if not adjusted:
                    raise yahoo.ProviderError(
                        "No completed Alpaca sessions for this ticker.", 404
                    )
                latest = adjusted[-1][0]
                if sessions.audit([latest], now)["unexpected_count"]:
                    raise ValueError("Unexpected session")
                raw = _bars(code, latest, latest, feed, "raw")
                break
            except FeedDenied:
                if feed == "iex":
                    raise yahoo.ProviderError(
                        "Alpaca denied access. Check the paper keys and data plan."
                    ) from None
        if len(raw) != 1 or raw[0][0] != latest:
            raise ValueError("Missing matching close")
        audit = sessions.audit([day for day, _ in adjusted], now)
        if audit["unexpected_count"] or audit["stale_sessions"] > 3:
            raise ValueError("Stale or off-calendar history")
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        OverflowError,
        AttributeError,
    ) as exc:
        raise yahoo.ProviderError(
            "Alpaca daily data is unavailable or incomplete. Try later."
        ) from exc
    # Keep raw dollars at the last observation, rebase all earlier total returns.
    rows = tuple((day, adj / adjusted[-1][1] * raw[0][1], adj) for day, adj in adjusted)
    name, exchange, _ = public_data.listings().get(symbol, (symbol, "US", None))
    return yahoo.Market(
        symbol,
        name,
        exchange,
        now,
        None,
        rows,
        (),
        0,
        0,
        source="Alpaca " + feed.upper(),
    )


def _headers():
    return {
        "APCA-API-KEY-ID": os.environ["APCA_API_KEY_ID"].strip(),
        "APCA-API-SECRET-KEY": os.environ["APCA_API_SECRET_KEY"].strip(),
    }


def regular_session(now):
    local = now.astimezone(yahoo.NY)
    return (
        local.time() >= time(9, 30)
        and sessions.latest_close(now) < local.date()
        and sessions.latest_close(now + timedelta(hours=12)) == local.date()
    )


def with_trade(snapshot):
    """Use the latest regular-session IEX print only for display."""
    try:
        trade = live([snapshot.symbol])["trades"].get(snapshot.symbol)
    except yahoo.ProviderError:
        return snapshot
    return replace(snapshot, quote=trade) if trade else snapshot


def live(symbols):
    """One read per batch. Never fetch history or run research on a live tick."""
    now = datetime.now(UTC)
    if not regular_session(now):
        return {"open": False, "trades": {}}
    codes = tuple(sorted({symbol.replace("-", ".") for symbol in symbols}))
    return {
        "open": True,
        "previous": sessions.latest_close(now),
        "trades": _trades(codes, int(monotonic() // 5)),
    }


@lru_cache(maxsize=64)
def _trades(codes, bucket):
    try:
        response = yahoo.HTTP.get(
            "https://data.alpaca.markets/v2/stocks/trades/latest",
            params={"symbols": ",".join(codes), "feed": "iex"},
            headers=_headers(),
            follow_redirects=False,
            timeout=4,
        )
        response.raise_for_status()
        data = response.json()["trades"]
        if not isinstance(data, dict):
            raise TypeError
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise yahoo.ProviderError("IEX updates temporarily unavailable.") from None
    now = datetime.now(UTC)
    result = {}
    for code in codes:
        try:
            trade = data[code]
            stamp = datetime.fromisoformat(trade["t"])
            local = stamp.astimezone(yahoo.NY)
            if (
                stamp.tzinfo
                and stamp <= now
                and local.date() == now.astimezone(yahoo.NY).date()
                and local.time() >= time(9, 30)
                and yahoo._positive(trade["p"])
            ):
                result[code.replace(".", "-")] = {
                    "price": trade["p"],
                    "time": stamp,
                    "source": "Alpaca IEX",
                }
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    return result


def intraday(symbol):
    """Current session only. Align each completed IEX minute with its end time."""
    now = datetime.now(UTC)
    if not regular_session(now):
        return []
    return _minutes(
        yahoo.normalize(symbol).replace("-", "."),
        now.astimezone(yahoo.NY).date(),
        int(now.timestamp() // 60),
    )


@lru_cache(maxsize=32)
def _minutes(code, day, minute):
    start = datetime.combine(day, time(9, 30), yahoo.NY)
    end = datetime.fromtimestamp(minute * 60, UTC)
    if end <= start:
        return []
    try:
        res = yahoo.HTTP.get(
            URL,
            headers=_headers(),
            follow_redirects=False,
            timeout=5,
            params={
                "symbols": code,
                "timeframe": "1Min",
                "feed": "iex",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "limit": 500,
                "sort": "asc",
            },
        )
        res.raise_for_status()
        points = []
        for bar in res.json()["bars"].get(code, []):
            ts = datetime.fromisoformat(bar["t"]) + timedelta(minutes=1)
            if (
                start < ts <= end
                and yahoo._positive(bar["c"])
                and (not points or ts > points[-1][0])
            ):
                points.append((ts, bar["c"]))
        return points
    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
    ):
        return []
