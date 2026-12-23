from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from stocklens import api, forecast, tracker

START = date(2025, 3, 3)
END = date(2025, 3, 10)
ITEM = {
    "origin": START.isoformat(),
    "target": END.isoformat(),
    "symbol": "ABC",
    "source": "Finviz",
    "basis": "price",
    "id": 1,
    "actual": None,
    "spy": None,
}
SERIES = SimpleNamespace(
    source="Finviz",
    symbol="ABC",
    return_basis="price",
    rows=((START, 100, 50), (END, 52, 52)),
)


def test_same_basis_and_exact_closes_only():
    assert tracker.realized(SERIES, ITEM) == pytest.approx(0.04)
    for key, other in [
        ("origin", "2025-03-02"),
        ("target", "2025-03-11"),
        ("source", "Alpaca SIP"),
        ("symbol", "XYZ"),
        ("basis", "total"),
    ]:
        assert tracker.realized(SERIES, {**ITEM, key: other}) is None


def test_spy_dates_and_reinvestment():
    prices = {ITEM["origin"]: 100, ITEM["target"]: 102}
    assert tracker.benchmark(prices, None, ITEM) == pytest.approx(0.02)
    total = {**ITEM, "basis": "total"}
    assert tracker.benchmark(prices, None, total) is None
    assert tracker.benchmark(
        prices, {ITEM["origin"]: 3, ITEM["target"]: 1}, total
    ) == pytest.approx(0.03)
    assert tracker.benchmark(prices, {"2025-03-06": 1}, total) is None


def test_metrics_exclude_pending_and_unmatched():
    base = {
        **ITEM,
        "estimate": 0.03,
        "probability": 0.6,
        "horizon": 7,
        "issued": "2025-03-03T22:00:00Z",
        "verdict": "Buy",
    }
    rows = [
        base,
        {**base, "actual": 0.04, "spy": 0.01},
        {**base, "actual": -0.04, "verdict": "No Buy"},
        {**base, "actual": 0, "verdict": "Wait"},
    ]
    result = tracker.summary(rows)
    assert result["pending"] == 1 and result["completed"] == 3
    (metric,) = result["metrics"]
    assert metric["accuracy"] == pytest.approx(1 / 3)
    assert metric["mae"] == pytest.approx(0.11 / 3)
    assert metric["matched"] == 1 and metric["excess"] == pytest.approx(0.03)
    assert all(s["hits"] == 1 for s in result["signals"])
    assert tracker.summary([base])["metrics"] == []


def test_bounded_settlement_does_not_accept_caller_values(monkeypatch):
    monkeypatch.setattr(tracker, "enabled", lambda: True)
    monkeypatch.setattr(tracker, "_next", 0)
    monkeypatch.setattr(tracker, "load", lambda *a: SERIES)
    monkeypatch.setattr(tracker, "spy_series", lambda now: ({}, None))
    calls = []

    def fake(operation, payload):
        calls.append((operation, payload))
        if operation == "due":
            return [ITEM]

    monkeypatch.setattr(tracker, "rpc", fake)
    client = TestClient(api.app)
    for _ in range(2):
        res = client.post("/api/score-due", json={"id": 1, "actual": 10})
        assert res.status_code == 204 and not res.content
    assert [c[0] for c in calls] == ["due", "settle"]
    (result,) = calls[-1][1]["results"]
    assert result == {"id": 1, "actual": pytest.approx(0.04), "spy": None}


def test_configuration_and_offline(monkeypatch):
    monkeypatch.delenv("STOCKLENS_TRACKER_KEY", raising=False)
    assert tracker.record(SERIES, {})["status"] == "disabled"
    monkeypatch.setattr(tracker, "enabled", lambda: True)
    monkeypatch.setattr(tracker, "verdict", lambda snapshot: "Wait")

    def offline(*args):
        raise httpx.ReadTimeout("unavailable")

    monkeypatch.setattr(tracker, "rpc", offline)
    assert (
        tracker.record(SERIES, {"as_of": END, "close": 52, "forecasts": []})["status"]
        == "unavailable"
    )


def test_anchor_screen():
    series = SimpleNamespace(rows=[(START, 90, 90)] * 150 + [(START, 100, 100)] * 50)
    f = {
        "quarters": [{"actual": 2, "estimate": 1, "date": START}] * 4,
        "as_of": START,
        "revenue_growth": 0.08,
        "eps_growth": 0.05,
        "pe": 25,
        "forward": 20,
        "high": 110,
        "low": 80,
    }
    assert tracker.screen(series, f, START) == "Buy"
    assert tracker.screen(series, {**f, "eps": -1}, START) == "No Buy"
    assert (
        tracker.screen(series, {**f, "earnings_date": START + timedelta(days=3)}, START)
        == "Wait"
    )


def test_weight_uses_only_mature_predictions(monkeypatch):
    audit = []

    def capture(raw, actual, span):
        audit.append((raw.copy(), actual.copy()))
        return 0.15

    monkeypatch.setattr(forecast, "weight", capture)
    monkeypatch.setattr(
        forecast, "predict", lambda x, y, test: np.full(len(test), y.mean())
    )
    dates = [START + timedelta(days=i) for i in range(500)]
    prices = np.arange(500, dtype=float) + 20
    forecast.evaluate(dates, prices, np.ones((500, 1)), 30)
    assert len(audit) == 6 and len(audit[0][0]) == 0
    for (_, known), (_, block) in zip(
        audit[:-1], list(forecast.folds(np.arange(30, 499))), strict=True
    ):
        assert len(known) == max(0, block[0] - 30 - 126)
