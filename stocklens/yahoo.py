"""Read-only Yahoo Finance adapter for personal research, with bounded memory caches."""

import math
import re
import ssl
from collections import OrderedDict
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from functools import lru_cache
from threading import Lock
from time import monotonic
from zoneinfo import ZoneInfo

import httpx

from . import fundamentals, sessions

NY = ZoneInfo("America/New_York")
MARKETS = {"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS"}
SYMBOL = re.compile(r"[A-Z][A-Z0-9-]{0,14}")
BASE = "https://query1.finance.yahoo.com"
SEARCH = "https://query2.finance.yahoo.com/v1/finance/search"
HTTP = httpx.Client(
    headers={"User-Agent": "StockLens/1.0 (personal finance research)"},
    verify=ssl.create_default_context(),
    timeout=httpx.Timeout(15, connect=5),
    limits=httpx.Limits(max_connections=8),
)


class ProviderError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def normalize(symbol):
    ticker = symbol.strip().upper().replace(".", "-")
    if not SYMBOL.fullmatch(ticker):
        raise ProviderError("Enter a US equity ticker such as AAPL or BRK-B.", 422)
    return ticker


# Gate each service separately so an optional statements outage cannot block quotes.
_until = {}
_gates = {name: Lock() for name in ("search", "history", "statements")}


def _retry_seconds(header):
    if header:
        try:
            if header.isdecimal():
                return max(1, int(header))
            return max(
                1,
                math.ceil(
                    (parsedate_to_datetime(header) - datetime.now(UTC)).total_seconds()
                ),
            )
        except (ValueError, TypeError, OverflowError):
            pass
    return 120


class Throttled(ProviderError):
    def __init__(self, seconds):
        self.retry_after = seconds
        super().__init__(
            f"Yahoo Finance rate limit reached. Try again in {seconds} seconds.", 429
        )


def _read(url, params):
    service = (
        "search" if url == SEARCH else "history" if "/chart/" in url else "statements"
    )
    with _gates[service]:
        wait = _until.get(service, 0) - monotonic()
        if wait > 0:
            raise Throttled(math.ceil(wait))
        return _fetch(url, params, service)


def _fetch(url, params, service):
    try:
        r = HTTP.get(url, params=params)
        if r.status_code == 429:
            delay = _retry_seconds(r.headers.get("Retry-After"))
            _until[service] = monotonic() + delay
            raise Throttled(delay)
        if r.status_code == 404:
            raise ProviderError("No Yahoo Finance history for that ticker.", 404)
        r.raise_for_status()
        data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ProviderError(
            "Yahoo Finance is unavailable. Please retry later."
        ) from exc
    if not isinstance(data, dict):
        raise ProviderError("Unexpected response from Yahoo Finance.")
    return data


def search(query):
    key = query.strip().casefold()
    with _locks[hash(key) % len(_locks)]:
        try:
            return _search(key, int(monotonic() // 1800))
        except ProviderError as exc:
            if exc.status not in (429, 502):
                raise
            from . import backup

            results = backup.search(key)
            if results:
                return results
            raise


@lru_cache(maxsize=128)
def _search(query, bucket):
    quotes = _read(SEARCH, {"q": query, "quotesCount": 15, "newsCount": 0}).get(
        "quotes"
    )
    if not isinstance(quotes, list):
        raise ProviderError("Yahoo Finance search is unavailable.")
    return [
        {
            "symbol": q["symbol"],
            "name": q.get("longname") or q.get("shortname") or q["symbol"],
            "exchange": q.get("exchDisp") or q["exchange"],
        }
        for q in quotes
        if isinstance(q, dict)
        and q.get("quoteType") == "EQUITY"
        and q.get("exchange") in MARKETS
        and isinstance(q.get("symbol"), str)
        and SYMBOL.fullmatch(q["symbol"])
    ]


@dataclass(frozen=True)
class Market:
    symbol: str
    name: str
    exchange: str
    fetched_at: datetime
    quote: dict | None
    # Provider close and analysis series in the declared return basis.
    rows: tuple[tuple[date, float, float], ...]
    splits: tuple[tuple[date, float], ...]
    dividends: int
    incomplete: int
    retry_after: int | None = None
    source: str = "Yahoo Finance"
    return_basis: str = "total"


def _positive(v):
    return type(v) in (int, float) and math.isfinite(v) and v > 0


def _day(timestamp):
    return datetime.fromtimestamp(timestamp, NY).date()


def parse_chart(data, symbol, now):
    """Never combine partial intraday values with completed daily observations."""
    try:
        chart = data["chart"]
        if chart.get("error") or not chart.get("result"):
            raise ProviderError("No matching Yahoo Finance price history.", 404)
        item = chart["result"][0]
        meta = item["meta"]
        if meta["symbol"] != symbol or meta["dataGranularity"] != "1d":
            raise ProviderError(
                "Yahoo Finance returned an unexpected security or interval."
            )
        if (
            meta["currency"] != "USD"
            or meta["instrumentType"] != "EQUITY"
            or meta["exchangeName"] not in MARKETS
            or meta["exchangeTimezoneName"] != "America/New_York"
        ):
            raise ProviderError("StockLens supports USD equities on US exchanges.", 422)
        quote = None
        if _positive(meta.get("regularMarketPrice")) and _positive(
            meta.get("regularMarketTime")
        ):
            stamp = datetime.fromtimestamp(meta["regularMarketTime"], UTC)
            if stamp <= now:
                quote = {"price": meta["regularMarketPrice"], "time": stamp}
        completed = sessions.latest_close(now)
        stamps = item.get("timestamp") or []
        # Yahoo can omit the adjustment series until the first full session.
        if not any(_day(ts) <= completed for ts in stamps):
            stamps = []
        values = item.get("indicators", {})
        closes = values["quote"][0].get("close", []) if stamps else []
        adjusted = values["adjclose"][0]["adjclose"] if stamps else []
        rows = []
        invalid = 0
        for ts, price, adj in zip(stamps, closes, adjusted, strict=True):
            day = _day(ts)
            if day > completed:
                continue
            if not (_positive(price) and _positive(adj)):
                invalid += 1
                continue
            if rows and day <= rows[-1][0]:
                raise ProviderError(
                    "Yahoo Finance returned duplicate or unordered trading dates."
                )
            rows.append((day, float(price), float(adj)))
        if not rows and (invalid or not quote):
            raise ProviderError("No usable adjusted daily prices from Yahoo Finance.")
        events = item.get("events") or {}
        splits = tuple(
            (_day(e["date"]), e["numerator"] / e["denominator"])
            for e in events.get("splits", {}).values()
        )
        if any(not _positive(ratio) for _, ratio in splits):
            raise ProviderError("Invalid split ratio in Yahoo Finance history.")
        return Market(
            symbol,
            meta.get("longName") or meta.get("shortName") or symbol,
            meta.get("fullExchangeName") or meta["exchangeName"],
            now,
            quote,
            tuple(rows),
            splits,
            len(events.get("dividends", {})),
            invalid,
        )
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        OverflowError,
        OSError,
        AttributeError,
        ZeroDivisionError,
    ) as exc:
        raise ProviderError(
            "Incomplete or inconsistent Yahoo Finance daily series."
        ) from exc


# Limit duplicate fetches for simultaneous requests. Failed requests are not cached.
_locks = [Lock() for _ in range(16)]


_gates_cache = Lock()
_recent = OrderedDict()


def market(symbol):
    symbol = normalize(symbol)
    with _gates_cache:
        prior = _recent.get(symbol)
        if prior and monotonic() - prior[0] < 300:
            return prior[1]
        try:
            result = _market(symbol)
        except ProviderError as exc:
            if exc.status not in (429, 502):
                raise
            from . import backup

            result = backup.market(symbol, datetime.now(UTC))
            if result is None:
                if (
                    isinstance(exc, Throttled)
                    and prior
                    and monotonic() - prior[0] < 3600
                ):
                    return replace(prior[1], retry_after=exc.retry_after)
                raise
        _recent[symbol] = (monotonic(), result)
        _recent.move_to_end(symbol)
        if len(_recent) > 64:
            _recent.popitem(last=False)
        return result


def _market(symbol):
    now = datetime.now(UTC)
    data = _read(
        f"{BASE}/v8/finance/chart/{symbol}",
        {
            "period1": int((now - timedelta(days=4018)).timestamp()),
            "period2": int(now.timestamp()),
            "interval": "1d",
            "events": "div,splits",
            "includeAdjustedClose": "true",
        },
    )
    return parse_chart(data, symbol, now)


@lru_cache(maxsize=64)
def _statements(symbol, bucket):
    end = datetime.now(UTC)
    return _read(
        f"{BASE}/ws/fundamentals-timeseries/v1/finance/timeseries/{symbol}",
        {
            "symbol": symbol,
            "type": ",".join(fundamentals.FIELDS),
            "period1": int((end - timedelta(days=5 * 365)).timestamp()),
            "period2": int(end.timestamp()),
        },
    )


def cash_flow(snapshot):
    if snapshot.source != "Yahoo Finance":
        return fundamentals.unavailable(
            "Automatic valuation is unavailable on the backup feed. Verify share and split basis before entering cash flow."
        )
    try:
        with _locks[hash(snapshot.symbol) % len(_locks)]:
            payload = _statements(snapshot.symbol, int(monotonic() // 21600))
    except ProviderError as exc:
        return fundamentals.unavailable(str(exc))
    return fundamentals.parse(
        payload,
        snapshot.rows[-1][0],
        list(snapshot.splits),
        expected_symbol=snapshot.symbol,
    )
