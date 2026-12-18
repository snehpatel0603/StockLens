"""A close-based pullback screen, independent of the long-run DCF assumptions."""

import numpy as np

MIN_CLOSES = 200


def _levels(p):
    anchor = float(p[-20:].mean())
    sigma = float(np.std(p[-20:] / p[-21:-1] - 1, ddof=1))
    slow = float(p[-200:].mean())
    fast = float(p[-50:].mean())
    return anchor / (1 + sigma / 2), anchor * (1 + sigma / 2), fast, slow


def _history(prices):
    # Non-overlapping 21-session positions. Enter one close after the signal.
    outcomes = []
    for t in range(MIN_CLOSES - 1, len(prices) - 22):
        if outcomes and t < outcomes[-1][0] + 21:
            continue
        low, high, fast, slow = _levels(prices[: t + 1])
        if fast > slow and max(low, slow) <= prices[t] <= high and prices[t] > slow:
            net = prices[t + 22] / prices[t + 1] * 0.999**2 - 1
            outcomes.append((t, float(net)))
    returns = [r for _, r in outcomes]
    return {
        "trades": len(returns),
        "positive": sum(r > 0 for r in returns),
        "median": float(np.median(returns)) if returns else None,
    }


def assess(adjusted, close, stale):
    if len(adjusted) < MIN_CLOSES:
        return {
            "verdict": "Insufficient history",
            "reason": "The trend screen needs 200 consecutive closes.",
        }
    p = np.asarray(adjusted, dtype=float) / adjusted[-1] * close
    low, high, fast, slow = _levels(p)
    if stale:
        verdict, reason = (
            "Wait",
            "The close is stale or cached during an outage. Refresh before acting.",
        )
    elif high <= slow:
        verdict, reason = (
            "No buy",
            "The entire pullback zone is below the 200-day trend.",
        )
    elif fast <= slow or close <= slow:
        verdict, reason = (
            "No buy",
            "The close and the 50-day average must both clear the 200-day trend.",
        )
    elif close > high:
        verdict, reason = (
            "Wait",
            "The trend is positive, but the close is above the pullback zone.",
        )
    elif close < low:
        verdict, reason = (
            "Wait",
            "The price has fallen through the zone. Wait for a recovery.",
        )
    else:
        verdict, reason = (
            "Buy candidate",
            "The closing price is in the pullback zone and the long-term trend is positive.",
        )
    return {
        "verdict": verdict,
        "reason": reason,
        "ma50": fast,
        "ma200": slow,
        "low": max(low, slow) if high > slow else None,
        "high": high if high > slow else None,
        "history": _history(p),
    }
