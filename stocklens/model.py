"""Fixed holdout baseline for research. All returns are decimal fractions."""

import numpy as np

HORIZON = 21
LOOKBACK = 63


def features(prices):
    daily = np.diff(prices) / prices[:-1]
    return [*(prices[-1] / prices[-1 - n] - 1 for n in (5, 21, 63)), daily[-21:].std()]


class Ridge:
    name = "ridge-v1"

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


def evaluate(prices, model_factory=Ridge):
    p = np.asarray(prices, dtype=float)
    if len(p) < 504:
        return {"status": "insufficient_history", "required_rows": 504}
    origins = np.arange(LOOKBACK, len(p) - HORIZON)
    x = np.array([features(p[i - LOOKBACK : i + 1]) for i in origins])
    y = p[origins + HORIZON] / p[origins] - 1
    split = int(0.8 * len(origins))
    # Every training outcome must be observable strictly before the first test origin.
    train = origins + HORIZON < origins[split]
    test = slice(split, None, HORIZON)
    model = model_factory().fit(x[train], y[train])
    error = model.predict(x[test]) - y[test]
    current = model_factory().fit(x, y)
    return {
        "status": "experimental",
        "model": model.name,
        "horizon_rows": HORIZON,
        "test_windows": len(error),
        "mae": float(np.mean(abs(error))),
        "zero_return_mae": float(np.mean(abs(y[test]))),
        "estimated_return": float(
            current.predict(np.array([features(p[-LOOKBACK - 1 :])]))[0]
        ),
    }
