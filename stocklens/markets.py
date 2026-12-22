"""Public market strip. Fixed instruments, independent of private research feeds."""

import ssl
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from threading import Lock
from time import monotonic

import httpx
from exchange_calendars.exchange_calendar_xnys import XNYSExchangeCalendar
from exchange_calendars.exchange_calendar_xtse import XTSEExchangeCalendar

from . import yahoo

INSTRUMENTS = {
    166: ("S&P 500", "indices/us-spx-500"),
    169: ("Dow 30", "indices/us-30"),
    14958: ("Nasdaq Composite", "indices/nasdaq-composite"),
    24441: ("S&P/TSX Composite", "indices/s-p-tsx-composite"),
    1538: ("CAD/USD", "currencies/cad-usd"),
}
_client = httpx.Client(verify=ssl.create_default_context(), timeout=5)
_lock = Lock()
_cache = {}
_refresh = 0.0


@lru_cache(maxsize=4)
def _schedule(exchange, year):
    calendar = {"US": XNYSExchangeCalendar, "Canada": XTSEExchangeCalendar}[exchange](
        start=f"{year}-01-01", end=f"{year + 1}-01-31"
    )
    return tuple(
        zip(
            calendar.schedule.open.array.to_pydatetime(),
            calendar.schedule.close.array.to_pydatetime(),
            strict=True,
        )
    )


def session(exchange, now):
    """Regular session only. Return the next change including scheduled early closes."""
    for start, end in _schedule(exchange, now.year):
        if now < end:
            return {"open": start <= now, "next": end if start <= now else start}
    raise ValueError("No upcoming session")


def parse(rows, code, now):
    """Use Eastern trading dates for stocks and the 17:00 ET rollover for FX."""
    points = []
    for row in rows:
        if (
            not isinstance(row, list)
            or len(row) < 5
            or not yahoo._positive(row[4])
            or not yahoo._positive(row[0])
        ):
            continue
        stamp = datetime.fromtimestamp(row[0] / 1000, UTC)
        if not now - timedelta(days=10) <= stamp <= now or (
            points and stamp <= points[-1][0]
        ):
            continue
        local = stamp.astimezone(yahoo.NY)
        day = (local + timedelta(hours=7)).date() if code == 1538 else local.date()
        points.append((stamp, day, row[4]))
    if not points or points[-1][0] < now - timedelta(days=7):
        return None
    latest = points[-1][1]
    start = next(i for i, p in enumerate(points) if p[1] == latest)
    previous = points[start - 1][2] if start else None
    return {
        "previous": previous,
        "values": [p[2] for p in points[start:]],
        "time": points[-1][0],
    }


def _read(code):
    try:
        response = _client.get(
            f"https://api.investing.com/api/financialdata/{code}/historical/chart/",
            params={
                "interval": "PT15M" if code == 1538 else "PT5M",
                "pointscount": 120,
            },
        )
        response.raise_for_status()
        return parse(response.json()["data"], code, datetime.now(UTC))
    except (
        httpx.HTTPError,
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        OverflowError,
        OSError,
    ):
        return None


def overview():
    global _refresh
    with _lock:
        if monotonic() >= _refresh:
            with ThreadPoolExecutor(max_workers=3) as pool:
                for code, quote in zip(
                    INSTRUMENTS, pool.map(_read, INSTRUMENTS), strict=True
                ):
                    if quote:
                        _cache[code] = quote
                    elif code in _cache:
                        _cache[code] = {**_cache[code], "cached": True}
            _refresh = monotonic() + 180
        now = datetime.now(UTC)
        quotes = []
        for code, (name, path) in INSTRUMENTS.items():
            item = {"name": name, "url": "https://www.investing.com/" + path}
            if code in _cache and now - _cache[code]["time"] < timedelta(days=7):
                item.update(_cache[code])
            quotes.append(item)
        return {
            "now": now,
            "sessions": {key: session(key, now) for key in ("US", "Canada")},
            "quotes": quotes,
        }
