"""Chronological, single-security forecast experiment. See MODEL.md for the protocol."""

from itertools import pairwise
from math import ceil

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor, GradientBoostingRegressor

MODEL_VERSION = "walk-forward-v3"
ONE_WAY_COST = 0.001
HORIZON = 21
LOOKBACK = 63
MIN_ROWS = 504
FOLD_WINDOWS = 6
INTERVAL_LEVEL = 0.8
BENCHMARK = "Zero return"


def features(prices):
    """Only the last 64 prices through the forecast origin are visible here."""
    p = np.asarray(prices, dtype=float)[-LOOKBACK - 1 :]
    daily = p[1:] / p[:-1] - 1
    return [
        *(p[-1] / p[-1 - n] - 1 for n in (1, 5, 21, 63)),
        daily[-21:].std(),
        daily.std(),
        p[-1] / p.max() - 1,
    ]


class Ridge:
    name = "ridge-v2"

    def fit(self, x, y):
        self.mean = x.mean(axis=0)
        self.scale = np.maximum(x.std(axis=0), 1e-8)
        z = (x - self.mean) / self.scale
        self.bias = y.mean()
        self.weights = np.linalg.solve(
            z.T @ z + np.eye(z.shape[1]), z.T @ (y - self.bias)
        )
        return self

    def predict(self, x):
        return self.bias + ((x - self.mean) / self.scale) @ self.weights


def _trees():
    return ExtraTreesRegressor(
        n_estimators=40,
        max_depth=4,
        min_samples_leaf=21,
        max_features=0.7,
        random_state=17,
        n_jobs=1,
    )


def _boosting():
    return GradientBoostingRegressor(
        n_estimators=32,
        max_depth=2,
        min_samples_leaf=21,
        max_features="sqrt",
        learning_rate=0.04,
        random_state=17,
    )


def _predict(factory, x, y, origins, horizon=HORIZON):
    """Fit once before a block. Indices count from the first usable feature row."""
    if factory is None:
        return np.zeros(len(origins))
    # The final training label ends one row BEFORE the first forecast.
    stop = int(origins[0]) - horizon
    fitted = factory().fit(x[:stop], y[:stop])
    prediction = np.asarray(fitted.predict(x[origins]), dtype=float)
    if prediction.shape != origins.shape or not np.all(np.isfinite(prediction)):
        raise ValueError("Expected one finite return per forecast origin")
    # A long position in a stock cannot lose more than its original value.
    return np.maximum(-1.0, prediction)


def _splits(n, horizon=HORIZON):
    # First origin leaves 126 mature training outcomes after the purge.
    origins = np.arange(126 + horizon, n - LOOKBACK - horizon, horizon)
    test = origins[origins + LOOKBACK >= int(0.8 * n)]
    prior = origins[origins + horizon < test[0]]
    # Only show an interval if 10+ calibration and 8+ selection windows fit.
    if len(prior) < 19:
        return prior, np.array([], dtype=int), test
    calibration = prior[-max(10, len(prior) // 4) :]
    return prior[prior + horizon < calibration[0]], calibration, test


def _quantile(errors):
    rank = ceil((len(errors) + 1) * INTERVAL_LEVEL)
    return float(np.sort(errors)[rank - 1])


def _adaptive_wins(errors, scale):
    # Score progressively, excluding the immediately preceding window because
    # its label ends at the current origin. Never inspect calibration or test.
    if len(errors) < 30:
        return False

    def score(s):
        loss = []
        for i in range(13, len(errors)):
            width = _quantile(errors[: i - 1] / s[: i - 1]) * s[i]
            loss.append(
                2 * width + 2 / (1 - INTERVAL_LEVEL) * max(errors[i] - width, 0)
            )
        return np.mean(loss)

    return score(scale) < score(np.ones_like(scale))


def _mae(errors):
    return float(np.mean(np.abs(errors)))


def _strategy(prices, origins, predictions, days, horizon=HORIZON):
    """Replay the preselected model, trading one close after each signal."""
    entries = origins + 1
    complete = entries + horizon < len(prices)
    entries = entries[complete]
    if not len(entries):
        return None
    exits = entries + horizon
    invested = predictions[complete] > 0
    # Positions are contiguous. Count only changes, starting and ending in cash.
    trades = int(np.count_nonzero(np.diff(invested, prepend=False, append=False)))
    growth = float(np.prod(prices[exits[invested]] / prices[entries[invested]]))
    buy_hold = float(prices[exits[-1]] / prices[entries[0]])
    return {
        "windows": len(entries),
        "start": str(days[entries[0]]) if days is not None else None,
        "end": str(days[exits[-1]]) if days is not None else None,
        "net_return": growth * (1 - ONE_WAY_COST) ** trades - 1,
        "buy_hold_return": buy_hold * (1 - ONE_WAY_COST) ** 2 - 1,
        "exposure": float(invested.mean()),
        "one_way_cost": ONE_WAY_COST,
        "trades": trades,
    }


def evaluate(prices, model_factory=None, *, days=None, horizon=HORIZON):
    """Run a model race, then audit the locked choice on a separate final block."""
    if horizon not in (5, HORIZON):
        raise ValueError("Expected 5 or 21 sessions")
    p = np.asarray(prices, dtype=float)
    if p.ndim != 1 or not np.all(np.isfinite(p) & (p > 0)):
        raise ValueError("Expected a vector of positive, finite adjusted prices")
    if days is not None and (
        len(days) != len(p) or any(a >= b for a, b in pairwise(days))
    ):
        raise ValueError("Expected one strictly increasing date per price")
    if len(p) < MIN_ROWS:
        return {"status": "insufficient_history", "required_rows": MIN_ROWS}

    def stamp(index):
        return str(days[index + LOOKBACK]) if days is not None else None

    x = np.array(
        [
            features(row)
            for row in np.lib.stride_tricks.sliding_window_view(p, LOOKBACK + 1)
        ]
    )
    y = p[LOOKBACK + horizon :] / p[LOOKBACK:-horizon] - 1
    selection, calibration, test = _splits(len(p), horizon)
    blocks = [
        selection[i : i + FOLD_WINDOWS] for i in range(0, len(selection), FOLD_WINDOWS)
    ]
    methods = {
        BENCHMARK: None,
        "Ridge": Ridge,
        "Extra trees": _trees,
        "Gradient boosting": _boosting,
    }
    if horizon == 5:
        # Keep the denser weekly walk-forward evaluation cheap on a single CPU.
        methods = {BENCHMARK: None, "Ridge": Ridge}
    if model_factory is not None:
        methods = {BENCHMARK: None, model_factory().name: model_factory}

    folds = [
        {
            "training_end": stamp(block[0] - 1),
            "start": stamp(block[0]),
            "end": stamp(block[-1] + horizon),
            "windows": len(block),
            "mae": {},
        }
        for block in blocks
    ]
    scores = {}
    validation_errors = {}
    for name, factory in methods.items():
        errors = []
        for fold, block in zip(folds, blocks, strict=True):
            residuals = _predict(factory, x, y, block, horizon) - y[block]
            fold["mae"][name] = _mae(residuals)
            errors.append(residuals)
        validation_errors[name] = np.abs(np.concatenate(errors))
        scores[name] = _mae(validation_errors[name])
    # The benchmark wins ties. Never choose a model based on test outcomes.
    choice = min(scores, key=scores.get)
    winner = methods[choice]

    radius = None
    if len(calibration):
        residuals = np.abs(
            _predict(winner, x, y, calibration, horizon) - y[calibration]
        )
        fixed = _quantile(residuals)
        # A blend of short and medium trailing daily volatilities, floored at 10 bp.
        scale = np.maximum(0.001, x[:, 4:6].mean(axis=1))
        adaptive = _adaptive_wins(validation_errors[choice], scale[selection])
        if not adaptive:
            scale = np.ones(len(x))
        multiplier = _quantile(residuals / scale[calibration])
        radii = multiplier * scale[test]
        radius = float(multiplier * scale[-1])

    predictions = {
        name: _predict(factory, x, y, test, horizon)
        for name, factory in methods.items()
    }
    actual = y[test]
    errors = {name: predicted - actual for name, predicted in predictions.items()}
    # Classify each origin by information known that day, never by realized returns.
    regimes = []
    for name, mask in (
        ("Trailing 63 up", x[test, 3] > 0),
        ("Trailing 63 flat/down", x[test, 3] <= 0),
    ):
        if mask.any():
            regimes.append(
                {
                    "name": name,
                    "windows": int(mask.sum()),
                    "mae": _mae(errors[choice][mask]),
                    "zero_return_mae": _mae(actual[mask]),
                }
            )

    strategy = _strategy(p, test + LOOKBACK, predictions[choice], days, horizon)
    estimate = float(_predict(winner, x, y, np.array([len(x) - 1]), horizon)[0])
    interval = None
    if radius is not None:
        interval = {
            "level": INTERVAL_LEVEL,
            "low": max(-1.0, estimate - radius),
            "high": estimate + radius,
            "coverage": float(np.mean(np.abs(errors[choice]) <= radii)),
            "method": "Volatility scaled" if adaptive else "Fixed",
            "mean_test_width": float(2 * radii.mean()),
            "fixed_width": 2 * fixed,
            "fixed_coverage": float(np.mean(np.abs(errors[choice]) <= fixed)),
            "calibration_windows": len(calibration),
        }
    return {
        "status": "experimental",
        "version": MODEL_VERSION,
        "model": choice,
        "horizon_rows": horizon,
        "test_windows": len(test),
        "mae": _mae(errors[choice]),
        "zero_return_mae": _mae(actual),
        "validation_windows": len(selection),
        "walk_forward_folds": len(blocks),
        "folds": folds,
        "frozen_test": True,
        "test_training_end": stamp(test[0] - 1),
        "test_start": stamp(test[0]),
        "test_end": stamp(test[-1] + horizon),
        "estimated_return": estimate,
        "interval": interval,
        "regimes": regimes,
        "candidates": [
            {
                "name": name,
                "validation_mae": scores[name],
                "mae": _mae(error),
                "rmse": float(np.sqrt(np.mean(error**2))),
            }
            for name, error in errors.items()
        ],
        "strategy": strategy,
        "backtest": [
            {
                "origin": stamp(i),
                "end": stamp(i + horizon),
                "predicted": float(predictions[choice][j]),
                "actual": float(actual[j]),
            }
            for j, i in enumerate(test)
        ],
    }
