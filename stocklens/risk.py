"""Historical adjusted-return risk and moving-block wealth scenarios."""

import itertools
from collections.abc import Sequence
from datetime import date
from math import isfinite
from numbers import Integral

import numpy as np

SESSIONS = 252
MIN_ROWS = SESSIONS + 1
PATHS = 10_000
BLOCK = 21
SEED = 42
START_USD = 10_000.0


def _prices(values):
    p = np.asarray(values, dtype=float)
    if p.ndim != 1 or not p.size or not np.all(np.isfinite(p) & (p > 0)):
        raise ValueError(
            "Expected a nonempty series of positive finite adjusted closes"
        )
    return p


def _drawdown(p: np.ndarray, days: Sequence[date]) -> dict:
    dd = p / np.maximum.accumulate(p) - 1
    trough = int(dd.argmin())
    result = {
        "current_drawdown": float(dd[-1]),
        "max_drawdown": float(dd[trough]),
        "peak_date": None,
        "trough_date": None,
        "recovery_date": None,
    }
    if dd[trough] < 0:
        # Use the last visit to the high before the first deepest trough.
        peak = int(np.flatnonzero(dd[:trough] == 0)[-1])
        recovery = np.flatnonzero(p[trough + 1 :] >= p[peak])
        result["peak_date"] = days[peak].isoformat()
        result["trough_date"] = days[trough].isoformat()
        if recovery.size:
            result["recovery_date"] = days[trough + 1 + int(recovery[0])].isoformat()
    return result


def _tail_95(returns: np.ndarray) -> tuple[float, float]:
    """Empirical loss quantile and mean of exactly the worst 5% of mass."""
    losses = np.sort(-returns)[::-1]
    # Integer arithmetic avoids rounding the rank at exact 5% boundaries.
    full, remainder = divmod(len(losses), 20)
    var = losses[full]
    es = (20 * losses[:full].sum() + remainder * var) / len(losses)
    return float(var), float(es)


def analyze(prices, days: Sequence[date], *, risk_free_rate: float = 0.0) -> dict:
    """Risk over all supplied sessions. Annual risk-free rate is a fraction."""
    p = _prices(prices)
    if len(days) != len(p) or any(a >= b for a, b in itertools.pairwise(days)):
        raise ValueError("Expected one strictly increasing date per price")
    if not isfinite(risk_free_rate) or risk_free_rate <= -1:
        raise ValueError("Effective annual risk-free rate must be finite and exceed -1")

    report = {
        "status": "insufficient_history",
        "required_rows": MIN_ROWS,
        "observations": len(p) - 1,
        "sessions_per_year": SESSIONS,
        "risk_free_rate": risk_free_rate,
        "annualized_volatility": None,
        "sharpe": None,
        "var_95": None,
        "expected_shortfall_95": None,
        **_drawdown(p, days),
    }
    if len(p) < MIN_ROWS:
        return report

    returns = np.diff(p) / p[:-1]
    sigma = returns.std(ddof=1)
    rf = np.expm1(np.log1p(risk_free_rate) / SESSIONS)
    # Even a perfectly constant growth rate can have floating point jitter.
    if sigma <= 1e-14:
        sigma = 0.0
    else:
        report["sharpe"] = float(np.sqrt(SESSIONS) * (returns.mean() - rf) / sigma)
    report["annualized_volatility"] = float(np.sqrt(SESSIONS) * sigma)
    report["var_95"], report["expected_shortfall_95"] = _tail_95(returns)
    report["status"] = "ok"
    return report


def simulate(prices, *, horizon: int = SESSIONS) -> dict:
    """Sample overlapping historical return blocks with replacement."""
    p = _prices(prices)
    if (
        isinstance(horizon, bool)
        or not isinstance(horizon, Integral)
        or not 1 <= horizon <= SESSIONS * 10
    ):
        raise ValueError("Horizon must be 1 to 2520 trading sessions")
    horizon = int(horizon)
    result = {
        "status": "insufficient_history",
        "observations": len(p) - 1,
        "required_rows": MIN_ROWS,
        "horizon": horizon,
        "paths": PATHS,
        "seed": SEED,
        "initial_wealth": START_USD,
        "block_size": BLOCK,
        "loss_probability": None,
        "bands": [],
    }
    if len(p) < MIN_ROWS:
        return result

    rng = np.random.default_rng(SEED)
    wealth = np.full(PATHS, START_USD)
    day = 0
    while True:
        q = np.percentile(wealth, [5, 25, 50, 75, 95])
        result["bands"].append(
            {
                "day": day,
                "p05": float(q[0]),
                "p25": float(q[1]),
                "p50": float(q[2]),
                "p75": float(q[3]),
                "p95": float(q[4]),
            }
        )
        if day == horizon:
            break
        length = min(BLOCK, horizon - day)
        starts = rng.integers(0, len(p) - length, size=PATHS)
        # The product of consecutive gross returns telescopes to one ratio.
        # Only hold current wealth, not a paths × horizon matrix.
        wealth *= p[starts + length] / p[starts]
        day += length

    result["status"] = "ok"
    result["loss_probability"] = float(np.mean(wealth < START_USD))
    return result
