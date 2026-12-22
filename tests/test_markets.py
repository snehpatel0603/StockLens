from datetime import UTC, datetime, timedelta

from stocklens import markets


def test_holidays_and_early_closes():
    thanksgiving = datetime(2026, 11, 26, 16, tzinfo=UTC)
    assert not markets.session("US", thanksgiving)["open"]
    assert markets.session("Canada", thanksgiving)["open"]
    friday = thanksgiving + timedelta(days=1)
    assert markets.session("US", friday)["next"] == friday.replace(hour=18)
    assert not markets.session("US", friday.replace(hour=18))["open"]
    assert markets.session("Canada", friday.replace(hour=18))["open"]
    july = datetime(2026, 7, 1, 15, tzinfo=UTC)
    assert not markets.session("Canada", july)["open"]
    assert markets.session("US", july)["next"] == july.replace(hour=20)


def bar(stamp, price):
    return [stamp.timestamp() * 1000, 0, 0, 0, price]


def test_prior_session_and_bad_ticks():
    now = datetime(2026, 12, 22, 16, tzinfo=UTC)
    prior = now - timedelta(days=1)
    rows = [
        bar(prior, 120),
        bar(now - timedelta(minutes=5), 125),
        bar(now, 0),
        bar(now, 124),
        bar(now, 128),
        bar(now + timedelta(minutes=5), 150),
    ]
    assert markets.parse(rows, 166, now) == {
        "previous": 120,
        "values": [125, 124],
        "time": now,
    }
    assert markets.parse(rows, 166, now + timedelta(days=10)) is None
    assert markets.parse([bar(now, 140)], 166, now)["previous"] is None


def test_fx_change_at_17_eastern():
    rollover = datetime(2026, 12, 22, 22, tzinfo=UTC)
    rows = [bar(rollover - timedelta(minutes=15), 0.70), bar(rollover, 0.71)]
    assert markets.parse(rows, 1538, rollover)["previous"] == 0.70


def test_partial_outage_and_cache(monkeypatch):
    calls = []

    def get(code):
        calls.append(code)
        if code == 166:
            return {"previous": 123, "values": [125], "time": datetime.now(UTC)}
        return None

    monkeypatch.setattr(markets, "_read", get)
    monkeypatch.setattr(markets, "_cache", {})
    monkeypatch.setattr(markets, "_refresh", 0)
    for _ in range(2):
        quotes = markets.overview()["quotes"]
        assert len(quotes) == 5 and quotes[0]["values"] == [125]
        assert "values" not in quotes[1]
    assert len(calls) == 5
    monkeypatch.setattr(markets, "_refresh", 0)
    monkeypatch.setattr(markets, "_read", lambda code: None)
    assert markets.overview()["quotes"][0]["cached"]


def test_snapshot_uses_only_matching_session(monkeypatch):
    now = datetime(2026, 12, 22, 16, tzinfo=UTC)
    t = now.timestamp()
    data = {
        "time": t - 600,
        "open": 100,
        "time|5": t - 300,
        "open|5": 103,
        "time[1]|60": t - 7200,
        "open[1]|60": 90,
        "close": 101,
        "change_abs": -2,
        "last_bar_update_time": t,
    }
    first = markets.tradingview(data, 166, now)
    assert first["values"] == [100, 103, 101]
    assert first["previous"] == 103
    monkeypatch.setattr(markets, "_cache", {166: first})
    data.update(last_bar_update_time=t + 10, close=102)
    assert markets.tradingview(data, 166, now)["values"] == [100, 103, 101, 102]
    assert markets.tradingview(data, 166, now + timedelta(days=8)) is None


def test_chart_failure_uses_alternate(monkeypatch):
    monkeypatch.setattr(markets, "_chart", lambda code: None)
    monkeypatch.setattr(markets, "_snapshot", lambda code: {"source": "TradingView"})
    assert markets._read(169) == {"source": "TradingView"}
