"""Keyless US company search and end-of-day price history."""

import re
from datetime import datetime, timedelta
from threading import Lock
from time import monotonic

import httpx

from . import sessions, yahoo

_locks = {"SEC": Lock(), "Nasdaq": Lock()}
_until = {}
_directory = {}
_refresh_at = 0
_directory_lock = Lock()


def _get(source, url, params=None):
    with _locks[source]:
        if monotonic() < _until.get(source, 0):
            return None
        try:
            response = yahoo.HTTP.get(
                url,
                params=params,
                headers={
                    "User-Agent": "StockLens/1.0 (https://github.com/snehpatel0603/StockLens)"
                },
                timeout=8,
            )
            if response.status_code == 429:
                _until[source] = monotonic() + yahoo._retry_seconds(
                    response.headers.get("Retry-After")
                )
            if response.status_code == 200:
                return response.json()
        except (httpx.HTTPError, ValueError):
            pass
        return None


def listings():
    """Cache one SEC directory for six hours, retry failed refreshes after a minute."""
    global _directory, _refresh_at
    with _directory_lock:
        if monotonic() < _refresh_at:
            return _directory
        data = _get("SEC", "https://www.sec.gov/files/company_tickers_exchange.json")
        records = {}
        if (
            isinstance(data, dict)
            and data.get("fields") == ["cik", "name", "ticker", "exchange"]
            and isinstance(data.get("data"), list)
        ):
            for row in data["data"]:
                if not isinstance(row, list) or len(row) != 4:
                    continue
                _, name, symbol, exchange = row
                if (
                    exchange in ("NYSE", "Nasdaq", "CBOE", "TXSE")
                    and isinstance(symbol, str)
                    and yahoo.SYMBOL.fullmatch(symbol)
                    and isinstance(name, str)
                    and name
                ):
                    records[symbol] = (name, exchange)
        _directory = records
        _refresh_at = monotonic() + (21600 if records else 60)
        return records


def search(query):
    key = query.casefold().replace(".", "-")
    matches = []
    for symbol, (name, exchange) in listings().items():
        code, title = symbol.casefold(), name.casefold().replace(".", "-")
        if code.startswith(key) or key in title:
            rank = (code != key, not title.startswith(key), not code.startswith(key))
            matches.append((rank, symbol, name, exchange))
    return [
        {"symbol": symbol, "name": name, "exchange": exchange, "source": "SEC"}
        for _, symbol, name, exchange in sorted(matches)[:15]
    ]


def market(symbol, now):
    """Nasdaq historical closes reflect splits and exclude distributions."""
    end = sessions.latest_close(now)
    code = symbol.replace("-", ".")
    payload = _get(
        "Nasdaq",
        f"https://api.nasdaq.com/api/quote/{code}/historical",
        {
            "assetclass": "stocks",
            "fromdate": (end - timedelta(days=4018)).isoformat(),
            "todate": end.isoformat(),
            "limit": 5000,
        },
    )
    try:
        data = payload["data"]
        if data["symbol"].replace("/", "-").replace(".", "-") != symbol:
            return None
        bars = data["tradesTable"]["rows"]
        if not isinstance(bars, list) or len(bars) != int(data["totalRecords"]):
            return None
        rows = []
        for bar in reversed(bars):
            day = datetime.strptime(bar["date"], "%m/%d/%Y").date()
            if day > end:
                continue
            raw = bar["close"]
            if not re.fullmatch(r"\$(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?", raw):
                return None
            price = float(raw[1:].replace(",", ""))
            if not yahoo._positive(price):
                return None
            rows.append((day, price, price))
        audit = sessions.audit([r[0] for r in rows], now)
        if not rows or audit["unexpected_count"] or audit["stale_sessions"] > 3:
            return None
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return None
    name, exchange = listings().get(symbol, (symbol, "US"))
    return yahoo.Market(
        symbol,
        name,
        exchange,
        now,
        None,
        tuple(rows),
        (),
        0,
        0,
        source="Nasdaq",
        return_basis="price",
    )
