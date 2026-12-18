"""NYSE session proxy for US equities, using scheduled closes in UTC."""

from bisect import bisect_right
from datetime import UTC, date, datetime
from functools import lru_cache
from itertools import pairwise

from exchange_calendars.exchange_calendar_xnys import XNYSExchangeCalendar


@lru_cache(maxsize=4)
def _schedule(start_year: int, end_year: int):
    # Own immutable copies. Avoid changing the global get_calendar registry
    # when concurrent requests need different history lengths.
    cal = XNYSExchangeCalendar(start=f"{start_year}-01-01", end=f"{end_year}-12-31")
    return tuple(cal.sessions.date), tuple(cal.schedule.close.array.to_pydatetime())


def _completed(now: datetime, first_year: int = 2012) -> tuple[date, ...]:
    if now.utcoffset() is None:
        raise ValueError("Session checks require a timezone-aware timestamp")
    utc = now.astimezone(UTC)
    # Include the previous December even for a query on New Year's Day.
    sessions, closes = _schedule(min(first_year, 2012, utc.year - 14), utc.year)
    return sessions[: bisect_right(closes, utc)]


def latest_close(now: datetime) -> date:
    """Date of the most recent session whose regular or early close has passed."""
    return _completed(now)[-1]


def audit(days: list[date], now: datetime) -> dict:
    """Count internal gaps separately from stale or out-of-calendar observations.

    The suffix days[contiguous_start:] contains only consecutive completed
    sessions. An unexpected trailing date leaves an empty suffix. The caller
    should remove partial daily bars before auditing a model input.
    """
    if any(a >= b for a, b in pairwise(days)):
        raise ValueError("Session dates must be unique and sorted oldest first")

    sessions = _completed(now, days[0].year if days else 2012)
    rank = {day: i for i, day in enumerate(sessions)}
    missing = []
    unexpected = 0
    start = 0
    previous = None
    for index, day in enumerate(days):
        current = rank.get(day)
        if current is None:
            unexpected += 1
            start = index + 1
            continue
        if previous is not None and current > previous + 1:
            missing.extend(sessions[previous + 1 : current])
            start = index
        previous = current
    return {
        "last_completed": sessions[-1].isoformat(),
        "missing_count": len(missing),
        "missing_sample": [d.isoformat() for d in missing[:5]],
        "unexpected_count": unexpected,
        "stale_sessions": len(sessions) - 1 - previous
        if previous is not None
        else None,
        "contiguous_start": start,
    }
