from datetime import date, timedelta

import pytest

from stocklens import learning, tracker


def examples(n=60, days=7):
    pairs = []
    for i in range(n):
        d = date(2025, 1, 1) + timedelta(days=i)
        a = {
            "origin": d.isoformat(),
            "target": (d + timedelta(days=days)).isoformat(),
            "horizon": days,
            "actual": -0.04,
            "estimate": 0.001,
            "probability": 0.505,
            "close_price": 10,
            "issued": d.isoformat() + "T21:10:00Z",
        }
        pairs.append((a, dict(a, estimate=-0.0015, probability=0.495)))
    return pairs


@pytest.mark.parametrize("news", [False, True])
def test_purged_learning_and_reversal(news):
    rows = examples()
    p = learning.calibrated(rows, 7, "2026-01-01", news=news)
    assert p["trained"] == 41 and p["tested"] == 12
    assert p["status"] == "active"
    a, b = rows[-1]
    result = learning.apply(p, a, b if news else None)
    assert result["pause"] and result["estimate"] == pytest.approx(
        -0.0015 if news else -0.004
    )
    assert result["probability"] == pytest.approx(0.495 if news else 0.475)
    for a, b in rows[-12:]:
        a["actual"] = 0.04
    assert learning.calibrated(rows, 7, "2026-01-01", news=news)["status"] == "baseline"


def test_cutoff_pending_duplicate_and_neutral():
    rows = examples()
    rows[0][0]["actual"] = None
    rows[1][1].update(rows[1][0])
    p = learning.calibrated(rows * 2, 7, rows[11][0]["target"], news=True)
    assert p["count"] == 9 and p["status"] == "collecting"
    assert learning.calibrated(rows, 30, "2026-01-01")["count"] == 0
    assert (
        learning.calibrated(examples(60, 30), 30, "2026-01-01")["status"]
        == "collecting"
    )


def test_requires_probability_and_mae_improvement():
    rows = examples()
    for a, b in rows[-12:]:
        a["actual"] = 0.0001
        a["estimate"] = 0.01
    p = learning.calibrated(rows, 7, "2026-01-01")
    assert p["mae_gain"] > 0 and p["brier_gain"] < 0 and p["status"] == "baseline"


def test_paired_anchor_and_pending():
    rows = examples()
    rows[-1][0]["actual"] = None
    control, variant = zip(*rows, strict=True)
    anchor = {"origin": control[-1]["origin"], "close": 10}
    p = tracker.compare(control, variant, anchor)[0]["learning"]
    assert p["pause"] and p["weight"] == 1
    assert (
        tracker.compare(control, variant, dict(anchor, close=12))[0]["learning"] is None
    )


def test_record_preserves_first_forecasts(monkeypatch):
    from types import SimpleNamespace

    rows = [dict(a, spy=None, verdict="Wait") for a, _ in examples()]
    rows[-1]["actual"] = None
    monkeypatch.setattr(tracker, "enabled", lambda: True)
    monkeypatch.setattr(tracker, "verdict", lambda s: "Buy")
    monkeypatch.setattr(tracker, "rpc", lambda op, payload: rows)
    snapshot = SimpleNamespace(symbol="ABC", source="Finviz", return_basis="price")
    report = {
        "as_of": date.fromisoformat(rows[-1]["origin"]),
        "close": 10,
        "forecasts": [],
    }
    result = tracker.record(snapshot, report)
    assert result["learning"][0]["pause"]
    assert result["latest"][0]["estimate"] == 0.001


def test_exclude_forecasts_after_trading_resumed():
    a, b = examples()[1]
    b["issued"] = "2025-01-03T14:30:00Z"
    assert learning.calibrated([(a, b)], 7, "2026-01-01", news=True)["count"] == 0
    assert learning.calibrated([(a, b)], 7, "2026-01-01")["count"] == 1
