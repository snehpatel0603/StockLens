"""Causality, evaluation and arithmetic checks for the 21-observation forecasts."""

import itertools
from datetime import date, timedelta

import numpy as np
import pytest

from stocklens import model


def dates(n):
    return [date(2010, 1, 1) + timedelta(days=i) for i in range(n)]


@pytest.mark.parametrize("n", [504, 769, 1200, 2900])
def test_scored_windows_and_purge_boundaries(n):
    selection, calibration, test = model._splits(n)
    assert len(selection) > model.FOLD_WINDOWS
    assert len(test) > 0
    assert test[0] + model.LOOKBACK >= int(0.8 * n)
    assert test[-1] + model.LOOKBACK + model.HORIZON < n
    for phase in (selection, calibration, test):
        assert np.all(np.diff(phase) == model.HORIZON)
    assert selection[-1] + model.HORIZON < test[0]
    if len(calibration):
        assert selection[-1] + model.HORIZON < calibration[0]
        assert calibration[-1] + model.HORIZON < test[0]


def test_mature_training_labels_and_row_local_features():
    seen = []

    class Spy(model.Ridge):
        def fit(self, x, y):
            seen.append((x, y))
            return super().fit(x, y)

    p = np.arange(100.0, 1300.0)
    model.evaluate(p, Spy)
    selection, calibration, test = model._splits(len(p))
    starts = [
        *selection[:: model.FOLD_WINDOWS],
        calibration[0],
        test[0],
        len(p) - model.LOOKBACK - 1,
    ]
    for (x, y), start in zip(seen, starts, strict=True):
        last = model.LOOKBACK + start - 1
        assert len(y) == start - model.HORIZON
        assert y[-1] == pytest.approx(p[last] / p[last - model.HORIZON] - 1)
        assert x[-1] == pytest.approx(model.features(p[: last - model.HORIZON + 1]))


def test_later_shock_cannot_change_validation_or_earlier_backtest():
    n = 1050
    days = dates(n)
    rng = np.random.default_rng(125)
    p = 50 * np.exp(np.cumsum(rng.normal(0.0015, 0.005, n)))
    before = model.evaluate(p, days=days)
    origin = before["backtest"][1]["origin"]
    i = days.index(date.fromisoformat(origin))
    earlier_features = model.features(p[: i + 1])
    p[i + 1 :] *= 0.65
    after = model.evaluate(p, days=days)
    assert before["model"] != model.BENCHMARK
    assert before["model"] == after["model"]
    assert before["folds"] == after["folds"]
    assert model.features(p[: i + 1]) == earlier_features
    assert before["backtest"][0] == after["backtest"][0]
    assert before["backtest"][1]["predicted"] == after["backtest"][1]["predicted"]
    assert before["backtest"][1]["actual"] != after["backtest"][1]["actual"]


def test_holdout_cannot_select_winner_or_calibrate_radius():
    p = 100 * 1.001 ** np.arange(1200)
    _, _, test = model._splits(len(p))
    report = model.evaluate(p)
    t = test[0] + model.LOOKBACK
    p[t:] = p[t] * 0.998 ** np.arange(len(p) - t)
    flipped = model.evaluate(p)
    assert report["model"] == flipped["model"] != model.BENCHMARK
    assert flipped["mae"] > flipped["zero_return_mae"]
    assert report["interval"]["high"] - report["estimated_return"] == pytest.approx(
        flipped["interval"]["high"] - flipped["estimated_return"]
    )


def test_accounting():
    n = 1150
    p = np.exp(np.cumsum(np.random.default_rng(42).normal(0, 0.01, n)))
    report = model.evaluate(p, days=dates(n))
    assert report["frozen_test"]
    assert report["test_start"] > report["test_training_end"]
    assert report["test_start"] > report["folds"][-1]["end"]
    assert all(f["training_end"] < f["start"] for f in report["folds"])
    names = [row["name"] for row in report["candidates"]]
    assert names == [model.BENCHMARK, "Ridge", "Extra trees", "Gradient boosting"]
    assert (
        report["model"]
        == min(report["candidates"], key=lambda m: m["validation_mae"])["name"]
    )
    assert sum(r["windows"] for r in report["regimes"]) == report["test_windows"]
    rows = report["backtest"]
    assert len(rows) == report["test_windows"]
    assert (
        rows[0]["origin"] == report["test_start"]
        and rows[-1]["end"] == report["test_end"]
    )
    assert all(a["end"] == b["origin"] for a, b in itertools.pairwise(rows))
    errors = np.array([abs(r["actual"] - r["predicted"]) for r in rows])
    assert report["mae"] == pytest.approx(errors.mean())
    interval = report["interval"]
    assert interval["calibration_windows"] >= 10
    assert interval["coverage"] == pytest.approx(
        np.mean(errors <= interval["high"] - report["estimated_return"])
    )


def test_flat_and_short_series():
    assert model.evaluate(np.ones(503))["status"] == "insufficient_history"
    flat = model.evaluate(np.ones(504))
    assert flat["interval"] is None
    assert flat["model"] == model.BENCHMARK
    assert flat["estimated_return"] == flat["mae"] == 0
    with pytest.raises(ValueError):
        model.evaluate([1, np.nan])
    with pytest.raises(ValueError):
        model.evaluate([2, 3], days=[date.today()] * 2)
