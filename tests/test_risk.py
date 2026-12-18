"""Cross-check the public API against small examples and direct compounding."""

import json
from datetime import date, timedelta

import numpy as np
import pytest

from stocklens.risk import analyze, simulate


def dates(p):
    return [date(2020, 1, 1) + timedelta(days=i) for i in range(len(p))]


def series(returns):
    return np.r_[100.0, 100 * np.cumprod(1 + np.asarray(returns))]


def test_drawdown_dates_and_recovery():
    p = [90, 100, 96, 100, 71, 50, 90, 100, 110, 99]
    r = analyze(p, dates(p))
    assert r["max_drawdown"] == pytest.approx(-0.5)
    assert r["current_drawdown"] == pytest.approx(-0.1)
    assert r["peak_date"] == "2020-01-04"
    assert r["trough_date"] == "2020-01-06"
    assert r["recovery_date"] == "2020-01-08"
    assert analyze(p[:-3], dates(p)[:-3])["recovery_date"] is None


def test_short_histories_and_denominator_guards():
    p = np.full(252, 50)
    r = analyze(p, dates(p))
    assert r["status"] == "insufficient_history"
    assert r["peak_date"] is None
    assert r["annualized_volatility"] is None
    assert r["var_95"] is None
    mc = simulate(p)
    assert mc["status"] == "insufficient_history"
    assert mc["loss_probability"] is None
    assert not mc["bands"]


def test_flat_market_never_counts_as_a_loss():
    p = np.ones(253)
    r = analyze(p, dates(p))
    assert r["annualized_volatility"] == 0
    assert r["sharpe"] is None
    assert r["expected_shortfall_95"] == 0
    mc = simulate(p)
    assert mc["loss_probability"] == 0
    assert mc["bands"][-1]["p05"] == 10000
    assert mc["bands"][-1]["day"] == 252
    json.dumps([r, mc], allow_nan=False)


def test_risk_free_conversion_and_annualization():
    returns = np.tile([-0.01, 0.012], 126)
    p = series(returns)
    r = analyze(p, dates(p), risk_free_rate=0.05)
    daily_rf = 1.05 ** (1 / 252) - 1
    sigma = np.sqrt(252 / 251) * 0.011
    assert r["observations"] == 252
    assert r["annualized_volatility"] == pytest.approx(np.sqrt(252) * sigma)
    assert r["sharpe"] == pytest.approx((0.001 - daily_rf) * np.sqrt(252) / sigma)


@pytest.mark.parametrize(
    ("returns", "var", "es"),
    [
        ([-0.02] * 12 + [-0.01] + [0] * 239, 0.01, (12 * 0.02 + 0.6 * 0.01) / 12.6),
        ([-0.02] * 13 + [0] * 247, 0.0, 0.02),
        ([0.001] * 252, -0.001, -0.001),
    ],
)
def test_historical_loss_sign_and_empirical_tail(returns, var, es):
    p = series(returns)
    r = analyze(p, dates(p))
    assert r["var_95"] == pytest.approx(var)
    assert r["expected_shortfall_95"] == pytest.approx(es)


def test_partial_blocks_and_exact_compounding():
    returns = np.sin(np.arange(252) / 7) * 0.02
    p = series(returns)
    mc = simulate(p, horizon=29)
    assert mc == simulate(p, horizon=29)
    assert mc["paths"] == 10000
    assert [b["day"] for b in mc["bands"]] == [0, 21, 29]
    rng = np.random.default_rng(mc["seed"])
    wealth = np.full(10000, 10000.0)
    for n in (21, 8):
        starts = rng.integers(0, len(returns) - n + 1, 10000)
        wealth *= np.prod(1 + returns[starts[:, None] + np.arange(n)], axis=1)
    for percentile in (5, 25, 50, 75, 95):
        assert mc["bands"][-1][f"p{percentile:02}"] == pytest.approx(
            np.percentile(wealth, percentile)
        )
    assert mc["loss_probability"] == np.mean(wealth < 10000)


@pytest.mark.parametrize("horizon", [0, True, 2.5, 2521])
def test_bad_horizon(horizon):
    with pytest.raises(ValueError):
        simulate(np.ones(253), horizon=horizon)


@pytest.mark.parametrize("p", [[], [1, np.nan], [0, 1], [1, np.inf], [-1, 1]])
def test_bad_prices(p):
    with pytest.raises(ValueError):
        analyze(p, dates(p))
    with pytest.raises(ValueError):
        simulate(p)


def test_invalid_metadata():
    p = [1, 2, 3]
    with pytest.raises(ValueError):
        analyze(p, dates(p)[::-1])
    with pytest.raises(ValueError):
        analyze(p, dates(p)[:1])
    with pytest.raises(ValueError):
        analyze(p, dates(p), risk_free_rate=-1)
