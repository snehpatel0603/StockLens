import numpy as np
import pytest

from stocklens import entry, model


def test_trend_zone_and_stale_guard():
    p = np.r_[np.linspace(65, 100, 180), np.full(20, 100.0)]
    result = entry.assess(p, 100, False)
    assert result["verdict"] == "Buy candidate"
    assert result["low"] <= 100 <= result["high"]
    assert entry.assess(p, 100, True)["verdict"] == "Wait"
    assert entry.assess(p[:-1], 100, False)["verdict"] == "Insufficient history"
    assert entry.assess(p[::-1], 65, False)["verdict"] == "No buy"
    p[-1] = 115
    assert entry.assess(p, 115, False)["verdict"] == "Wait"
    assert entry.assess(p * 10, 115, False)["low"] == pytest.approx(
        entry.assess(p, 115, False)["low"]
    )


def test_replay_requires_mature_exit_and_charges_both_sides():
    p = np.r_[np.linspace(65, 100, 180), np.full(20, 100.0), np.full(21, 120.0), 132.0]
    assert entry.assess(p[:-1], 120, False)["history"]["trades"] == 0
    stats = entry.assess(p, 132, False)["history"]
    assert stats["trades"] == stats["positive"] == 1
    assert stats["median"] == pytest.approx(1.1 * 0.999**2 - 1)


def test_weekly_test_cannot_change_prior_choices():
    p = np.exp(np.random.default_rng(42).normal(0, 0.01, 1500).cumsum())
    test = model._splits(len(p), 5)[2]
    before = model.evaluate(p, horizon=5)
    p[test[0] + model.LOOKBACK + 1 :] *= 1.5
    after = model.evaluate(p, horizon=5)
    assert before["model"] == after["model"]
    assert before["folds"] == after["folds"]
    assert before["horizon_rows"] == 5
    assert before["interval"]["method"] == after["interval"]["method"]
    assert before["interval"]["fixed_width"] == after["interval"]["fixed_width"]
    assert before["backtest"][0]["predicted"] == after["backtest"][0]["predicted"]
    assert before["backtest"][0]["actual"] != after["backtest"][0]["actual"]


def test_scaled_band_selection_rewards_useful_volatility():
    scale = np.tile([1.0, 10.0], 40)
    assert model._adaptive_wins(scale, scale)
    assert not model._adaptive_wins(np.ones(80), scale)
    assert not model._adaptive_wins(scale[:20], scale[:20])
