from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from stocklens.sessions import audit, latest_close


@pytest.mark.parametrize(
    ("moment", "closed"),
    [
        ("2024-11-29T17:59:59Z", "2024-11-27"),  # Black Friday, Thanksgiving holiday
        ("2024-11-29T18:00:00Z", "2024-11-29"),
        ("2024-12-01T12:00:00Z", "2024-11-29"),  # Sunday
        ("2024-03-08T20:59:59Z", "2024-03-07"),  # before US daylight saving
        ("2024-03-11T20:00:00Z", "2024-03-11"),  # after US daylight saving
        ("2025-01-01T00:02:00Z", "2024-12-31"),
        ("2025-01-09T23:00:00Z", "2025-01-08"),  # national day of mourning
        ("2012-10-30T23:00:00Z", "2012-10-26"),  # Hurricane Sandy closures
    ],
)
def test_completed_session(moment, closed):
    assert latest_close(datetime.fromisoformat(moment)) == date.fromisoformat(closed)


def test_calendar_offset_and_naive_guard():
    late = datetime(2024, 12, 25, 0, 1, tzinfo=timezone(timedelta(hours=5)))
    assert latest_close(late) == date(2024, 12, 24)
    with pytest.raises(ValueError):
        latest_close(datetime(2024, 12, 24))


def test_holidays_are_not_missing_and_no_pre_listing_gap():
    days = [date(2024, 11, x) for x in (27, 29)] + [date(2024, 12, 2)]
    assert audit(days, datetime(2024, 12, 3, 22, tzinfo=UTC)) == {
        "last_completed": "2024-12-03",
        "missing_count": 0,
        "missing_sample": [],
        "unexpected_count": 0,
        "stale_sessions": 1,
        "contiguous_start": 0,
    }


def test_gaps_and_unexpected_days_break_the_suffix():
    # Monday missing, Thursday holiday present, early close Friday present.
    days = [date(2024, 11, x) for x in (22, 26, 27, 28, 29)] + [date(2024, 12, 2)]
    report = audit(days, datetime(2024, 12, 2, 22, tzinfo=UTC))
    assert report["missing_count"] == 1
    assert report["missing_sample"] == ["2024-11-25"]
    assert report["unexpected_count"] == 1
    assert report["contiguous_start"] == 4
    assert report["stale_sessions"] == 0
    report = audit(days[:3], datetime(2024, 12, 2, 22, tzinfo=UTC))
    assert report["contiguous_start"] == 1
    assert report["stale_sessions"] == 2


def test_partial_today_and_no_history():
    now = datetime(2024, 11, 29, 17, tzinfo=UTC)
    assert audit([], now)["stale_sessions"] is None
    report = audit([date(2024, 11, 27), date(2024, 11, 29)], now)
    assert report["unexpected_count"] == 1
    assert report["contiguous_start"] == 2
    assert report["stale_sessions"] == 0


def test_calendar_cache_handles_long_and_short_requests():
    now = datetime(2025, 1, 2, 22, tzinfo=UTC)
    days = [date(2025, 1, 2)]
    first = audit(days, now)
    long = audit([date(2011, 12, 30), *days], now)
    assert long["missing_count"] > 3000
    assert len(long["missing_sample"]) == 5
    assert long["contiguous_start"] == 1
    assert audit(days, now) == first
    for invalid in (days * 2, [*days, date(2024, 12, 31)]):
        with pytest.raises(ValueError):
            audit(invalid, now)
