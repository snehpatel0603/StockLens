"""Optional US end-of-day feeds. Never combine bars across sources."""

import os
from datetime import date, timedelta
from threading import Lock
from time import monotonic

import httpx

from . import public_data, sessions, yahoo

_cooldowns = {}
_lock = Lock()


def providers(symbol=None):
    if key := os.getenv("TIINGO_API_KEY"):
        yield "Tiingo", key
    if token := os.getenv("EODHD_API_TOKEN"):
        yield "EODHD", token
    elif symbol in ("AAPL", "AMZN", "TSLA"):
        # Public documentation token only supports selected examples.
        yield "EODHD", "demo"


def _get(provider, key, path, params):
    if provider == "Tiingo":
        base = "https://api.tiingo.com"
        headers = {"Authorization": "Token " + key}
    else:
        base = "https://eodhd.com/api"
        headers = {}
        params = {**params, "fmt": "json", "api_token": key}
    with _lock:
        if monotonic() < _cooldowns.get(provider, 0):
            return None
        try:
            r = yahoo.HTTP.get(base + path, params=params, headers=headers)
            if r.status_code == 429:
                _cooldowns[provider] = monotonic() + yahoo._retry_seconds(
                    r.headers.get("Retry-After")
                )
            if r.status_code != 200:
                return None
            return r.json()
        except (httpx.HTTPError, ValueError):
            return None


def search(query):
    for provider, key in providers():
        if provider == "Tiingo":
            items = _get(provider, key, "/tiingo/utilities/search", {"query": query})
        else:
            from urllib.parse import quote

            if query in (".", ".."):
                continue
            items = _get(
                provider,
                key,
                "/search/" + quote(query, safe=""),
                {"exchange": "US", "type": "stock"},
            )
        if not isinstance(items, list):
            continue
        hits = []
        for row in items:
            if not isinstance(row, dict):
                continue
            if provider == "Tiingo":
                if (
                    row.get("assetType") != "Stock"
                    or row.get("exchange")
                    not in ("NASDAQ", "NYSE", "NYSE ARCA", "NYSE MKT")
                    or not row.get("isActive")
                ):
                    continue
                ticker, name = row.get("ticker"), row.get("name")
            else:
                if (
                    row.get("Exchange") != "US"
                    or row.get("Currency") != "USD"
                    or row.get("Type") != "Common Stock"
                ):
                    continue
                ticker, name = row.get("Code"), row.get("Name")
            if isinstance(ticker, str) and yahoo.SYMBOL.fullmatch(ticker):
                hits.append(
                    {
                        "symbol": ticker,
                        "name": name or ticker,
                        "exchange": "US",
                        "source": provider,
                    }
                )
        if hits:
            return hits[:15]
    return public_data.search(query)


def market(symbol, now):
    start = (now.date() - timedelta(days=4018)).isoformat()
    end = sessions.latest_close(now)
    for provider, key in providers(symbol):
        if provider == "Tiingo":
            data = _get(
                provider,
                key,
                f"/tiingo/daily/{symbol}/prices",
                {
                    "startDate": start,
                    "endDate": end.isoformat(),
                    "resampleFreq": "daily",
                },
            )
        else:
            data = _get(
                provider,
                key,
                f"/eod/{symbol}.US",
                {"from": start, "to": end.isoformat(), "order": "a"},
            )
        if not isinstance(data, list) or not data:
            continue
        try:
            rows = []
            for bar in data:
                day = date.fromisoformat(bar["date"][:10])
                if day > end:
                    continue
                price = bar["close"]
                adjusted = bar["adjClose" if provider == "Tiingo" else "adjusted_close"]
                if not yahoo._positive(price) or not yahoo._positive(adjusted):
                    raise ValueError("Bad price pair")
                rows.append((day, float(price), float(adjusted)))
            audit = sessions.audit([r[0] for r in rows], now)
            if not rows or audit["unexpected_count"] or audit["stale_sessions"] > 3:
                continue
            return yahoo.Market(
                symbol, symbol, "US", now, None, tuple(rows), (), 0, 0, source=provider
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return public_data.market(symbol, now) or public_data.delayed_market(symbol, now)
