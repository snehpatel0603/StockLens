"""Keyless US company search and end-of-day price history."""

import json
import logging
import re
from datetime import datetime, timedelta
from functools import lru_cache
from html import unescape
from threading import Lock
from time import monotonic

import httpx

from . import sessions, yahoo

_log = logging.getLogger(__name__)
_locks = {
    "Nasdaq RSS": Lock(),
    "Finviz": Lock(),
    "SEC": Lock(),
    "Nasdaq": Lock(),
    "Nasdaq Trader": Lock(),
}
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
            if response.status_code == 403:
                # Hosted ranges may be denied. Avoid repeating rejected requests.
                _until[source] = monotonic() + 900
            if response.status_code == 429:
                _until[source] = monotonic() + yahoo._retry_seconds(
                    response.headers.get("Retry-After")
                )
            if response.status_code == 200:
                return (
                    response.text
                    if source in ("Nasdaq Trader", "Finviz", "Nasdaq RSS")
                    else response.json()
                )
            _log.warning("%s returned HTTP %d", source, response.status_code)
        except (httpx.HTTPError, ValueError) as exc:
            # Never log request URLs, ticker queries, credentials or provider bodies.
            _log.warning("%s request failed (%s)", source, type(exc).__name__)
        return None


def _trader_listings():
    contents = _get(
        "Nasdaq Trader", "https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt"
    )
    if not isinstance(contents, str) or not contents.startswith(
        "Nasdaq Traded|Symbol|Security Name|Listing Exchange|Market Category|ETF|Round Lot Size|Test Issue|"
    ):
        return {}
    exchanges = {
        "N": "NYSE",
        "Q": "Nasdaq",
        "A": "NYSE American",
        "P": "NYSE Arca",
        "Z": "CBOE",
        "V": "IEX",
    }
    records = {}
    for line in contents.splitlines()[1:]:
        fields = line.split("|")
        if len(fields) < 8 or fields[0] != "Y" or fields[5] != "N" or fields[7] != "N":
            continue
        code = fields[1].replace(".", "-")
        name = fields[2].strip()
        if (
            fields[3] in exchanges
            and yahoo.SYMBOL.fullmatch(code)
            and re.search(
                r"\b(common|ordinary|depositary|depository|class [a-z])\b",
                name,
                re.IGNORECASE,
            )
            and not re.search(
                r"\b(warrants?|rights?|units?|preferred|notes?)\b", name, re.IGNORECASE
            )
        ):
            records[code] = (name, exchanges[fields[3]], "Nasdaq Trader")
    return records


def listings():
    """Cache one live directory for six hours, retry failed refreshes after a minute."""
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
                    records[symbol] = (name, exchange, "SEC")
        _directory = records or _trader_listings()
        _refresh_at = monotonic() + (21600 if _directory else 60)
        return _directory


def search(query):
    key = query.casefold().replace(".", "-")
    matches = []
    for symbol, (name, exchange, source) in listings().items():
        code, title = symbol.casefold(), name.casefold().replace(".", "-")
        if code.startswith(key) or key in title:
            rank = (code != key, not title.startswith(key), not code.startswith(key))
            matches.append((rank, symbol, name, exchange, source))
    return [
        {"symbol": symbol, "name": name, "exchange": exchange, "source": source}
        for _, symbol, name, exchange, source in sorted(matches)[:15]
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
    if payload is None:
        return None
    try:
        data = payload["data"]
        if data["symbol"].replace("/", "-").replace(".", "-") != symbol:
            return None
        bars = data["tradesTable"]["rows"]
        if not isinstance(bars, list) or len(bars) != int(data["totalRecords"]):
            _log.warning("Nasdaq returned an incomplete page")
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
            _log.warning("Nasdaq did not pass session checks")
            return None
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        _log.warning("Nasdaq returned unusable history (%s)", type(exc).__name__)
        return None
    name, exchange, _ = listings().get(symbol, (symbol, "US", None))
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


@lru_cache(maxsize=12)
def _stock_page(symbol, bucket):
    # Shared by history and earnings. Never execute provider scripts.
    return _get("Finviz", "https://finviz.com/stock", {"t": symbol}) or ""


def stock_page(symbol):
    return _stock_page(yahoo.normalize(symbol), int(monotonic() // 300))


def daily_chart(symbol):
    page = stock_page(symbol)
    match = re.search(r"\bvar\s+data\s*=\s*(?=\{)", page)
    if not match:
        return None
    try:
        chart = json.JSONDecoder().raw_decode(page, match.end())[0]
        if (
            chart["ticker"].replace(".", "-") != symbol
            or chart["timeframe"] != "d"
            or chart["instrument"] != "stock"
        ):
            return None
        return chart
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None


def delayed_market(symbol, now):
    chart = daily_chart(symbol)
    if not chart:
        return None
    page = stock_page(symbol)
    try:
        today = now.astimezone(yahoo.NY).date()
        cutoff = sessions.latest_close(now - timedelta(minutes=20))
        rows = []
        quote = None
        previous = None
        for ts, price in zip(chart["date"], chart["close"], strict=True):
            day = yahoo._day(ts)
            if (
                not yahoo._positive(price)
                or day > today
                or day.year < 2012
                or (previous and day <= previous)
            ):
                return None
            previous = day
            if day <= cutoff:
                rows.append((day, price, price))
            elif day == today and not (
                chart.get("premarket") or chart.get("aftermarket")
            ):
                stamp = datetime.fromtimestamp(chart["lastTime"], yahoo.NY)
                if (
                    stamp.date() == day
                    and stamp <= now
                    and (stamp.hour, stamp.minute) >= (9, 30)
                ):
                    quote = {
                        "price": price,
                        "time": stamp,
                        "source": "Finviz · Delayed",
                    }
        if not rows or previous.strftime("%Y%m%d") != str(chart["lastDate"]):
            return None
        quality = sessions.audit([r[0] for r in rows], now)
        if quality["unexpected_count"] or quality["stale_sessions"] > 3:
            return None
        title = re.search(r"<title>[^<]+? - ([^<]+?) Stock Price", page)
        return yahoo.Market(
            symbol,
            unescape(title[1]) if title else symbol,
            "US",
            now,
            quote,
            tuple(rows),
            (),
            0,
            len(chart["date"]) - len(rows),
            source="Finviz",
            return_basis="price",
        )
    except (
        KeyError,
        ValueError,
        AttributeError,
        TypeError,
        OSError,
        OverflowError,
        RecursionError,
    ):
        return None
