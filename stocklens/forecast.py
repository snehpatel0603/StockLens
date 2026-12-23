"""Calendar-horizon return experiments with strictly matured training labels."""

from bisect import bisect_left
from datetime import timedelta
from functools import lru_cache
from math import isfinite
from threading import Lock

import numpy as np

from . import disclosures, model, public_data, sessions, yahoo

HORIZONS = (7, 30, 90)
MIN_CLOSES = 400
_lock = Lock()


def supplements(days, chart):
    """Join on trading dates. Release-day earnings are never available at that close."""
    result = np.full((len(days), 3), np.nan)
    if not chart:
        return result
    try:
        bars = {}
        for stamp, price, volume in zip(
            chart["date"], chart["close"], chart["volume"], strict=True
        ):
            day = yahoo._day(stamp)
            if day in bars or not yahoo._positive(price) or not yahoo._positive(volume):
                return result
            bars[day] = (price, volume)
        events = {}
        for event in chart.get("chartEvents", []):
            if event.get("eventType") != "chartEvent/earnings":
                continue
            eps = event.get("epsReportedActual")
            if type(eps) not in (int, float) or not isfinite(eps):
                continue
            day = yahoo._day(event["dateTimestamp"])
            events[day] = eps
        dates = sorted(events)
        volumes = np.array([bars.get(d, (None, np.nan))[1] for d in days])
        for i, d in enumerate(days):
            if d not in bars:
                continue
            if i >= 20:
                result[i, 0] = volumes[i] / np.mean(volumes[i - 20 : i]) - 1
            j = bisect_left(dates, d)
            if not j or (d - dates[j - 1]).days > 140:
                continue
            eps = events[dates[j - 1]]
            if j >= 4 and 240 <= (dates[j - 1] - dates[j - 4]).days <= 310:
                result[i, 1] = sum(events[t] for t in dates[j - 4 : j]) / bars[d][0]
            if j >= 5 and 330 <= (dates[j - 1] - dates[j - 5]).days <= 400:
                old = events[dates[j - 5]]
                if old:
                    result[i, 2] = (eps - old) / abs(old)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
        result.fill(np.nan)
    return result


def filing_features(days, records):
    values = np.full((len(days), 3), np.nan)
    if not records:
        return values
    for i, day in enumerate(days):
        # Conservative embargo through the entire filing day, including early closes.
        recent = [r for r in records if 0 < (day - r["filed"].date()).days <= 90]
        if not recent:
            continue
        for col, action in enumerate(("Buy", "Sale")):
            values[i, col] = np.log1p(
                sum(r["value"] for r in recent if r["action"] == action)
            )
        values[i, 2] = sum(r["large_buy"] for r in recent)
    return values


def features(prices, extra):
    technical = np.array(
        [model.features(prices[i - 63 : i + 1]) for i in range(63, len(prices))]
    )
    return np.column_stack((technical, np.asarray(extra, dtype=float)[63:]))


def predict(x, y, test):
    # Keep native libraries off the landing page and all fits single-threaded.
    import lightgbm as lgb
    import xgboost as xgb

    light = lgb.train(
        {
            "objective": "regression",
            "learning_rate": 0.05,
            "num_leaves": 4,
            "max_depth": 2,
            "min_data_in_leaf": 24,
            "num_threads": 1,
            "verbosity": -1,
            "seed": 17,
            "force_col_wise": True,
        },
        lgb.Dataset(x, label=y),
        num_boost_round=24,
    )
    boost = xgb.train(
        {
            "objective": "reg:squarederror",
            "eta": 0.05,
            "max_depth": 2,
            "min_child_weight": 24,
            "tree_method": "hist",
            "nthread": 1,
            "seed": 17,
        },
        xgb.DMatrix(x, label=y, nthread=1),
        num_boost_round=24,
    )
    return np.maximum(
        -1, (light.predict(test, num_threads=1) + boost.inplace_predict(test)) / 2
    )


def folds(ends):
    # Each block is predicted by a frozen model. Purge overlapping outcomes.
    first = int(ends[95]) + 1
    for block in np.array_split(np.arange(first, len(ends)), 5):
        if block.size:
            yield int(np.searchsorted(ends, block[0])), block


def probability(prediction, errors, span):
    # Shrink overlapping observations toward even odds using effective sample size.
    empirical = (np.count_nonzero(errors > -prediction) + span) / (
        len(errors) + 2 * span
    )
    # A weak directional estimate warrants conservative probability changes.
    return float(0.5 + 0.25 * (empirical - 0.5))


def weight(raw, actual, span):
    """Start conservative. Increase tree exposure only with mature MAE evidence."""
    if len(actual) < 30:
        return 0.15
    improvement = np.abs(actual) - np.abs(raw - actual)
    # Approximate one independent observation per holding period.
    noise = np.std(improvement) * np.sqrt(span / len(actual))
    if noise < 1e-12:
        return 0.15
    return float(np.clip(0.15 + 0.15 * np.mean(improvement) / noise, 0.05, 0.75))


def evaluate(days, prices, x, horizon):
    offset = timedelta(days=horizon)
    ends = np.array([bisect_left(days, d + offset) for d in days])
    ends = ends[ends < len(days) - 1]
    outcomes = prices[ends] / prices[: len(ends)] - 1
    span = horizon * 5 / 7
    residuals = []
    raw = np.zeros(len(ends))
    first = None
    records = []
    for training, block in folds(ends):
        if first is None:
            first = int(block[0])
        past = slice(first, training)
        share = weight(raw[past], outcomes[past], span)
        raw[block] = predict(x[:training], outcomes[:training], x[block])
        predictions = share * raw[block]
        for i, pred in zip(block, predictions, strict=True):
            known = np.array([e for end, e in residuals if end < i])
            if len(known) >= 30:
                records.append(
                    (
                        int(i),
                        float(pred),
                        float(outcomes[i]),
                        probability(pred, known, span),
                        raw[i],
                    )
                )
            residuals.append((ends[i], outcomes[i] - pred))
    if len(records) < 10:
        return {"days": horizon, "status": "insufficient_history"}
    share = weight(raw[first:], outcomes[first:], span)
    estimate = share * float(predict(x[: len(ends)], outcomes, x[-1:])[0])
    errors = np.array([e for _, e in residuals])
    low, high = np.quantile(errors, [0.1, 0.9]) + estimate
    calendar, _ = sessions._schedule(days[-1].year, days[-1].year + 1)
    target = calendar[bisect_left(calendar, days[-1] + offset)]
    _, pred, actual, prob, original = np.array(records).T
    nonoverlapping = 0
    next_origin = 0
    for origin, *_ in records:
        if origin >= next_origin:
            nonoverlapping += 1
            next_origin = ends[origin]
    return {
        "status": "ok",
        "days": horizon,
        "target": target,
        "estimated_return": estimate,
        "ensemble_weight": share,
        "positive_probability": probability(estimate, errors, span),
        "lower": max(-1.0, float(low)),
        "upper": max(-1.0, float(high)),
        "backtest": {
            "start": days[records[0][0]],
            "end": days[ends[records[-1][0]]],
            "windows": len(records),
            "nonoverlapping": nonoverlapping,
            "mae": float(np.mean(abs(pred - actual))),
            "original_mae": float(np.mean(abs(original - actual))),
            "flat_mae": float(np.mean(abs(actual))),
            "brier": float(np.mean((prob - (actual > 0)) ** 2)),
        },
    }


@lru_cache(maxsize=24)
def _fit(symbol, source, basis, rows, extra):
    days = tuple(r[0] for r in rows)
    prices = np.array([r[2] for r in rows], dtype=float)
    x = features(prices, extra)
    return {
        "status": "ok",
        "symbol": symbol,
        "source": source,
        "return_basis": basis,
        "as_of": days[-1],
        "close": rows[-1][1],
        "features": [
            name
            for name, v in zip(
                (
                    "volume",
                    "earnings_yield",
                    "eps_growth",
                    "insider_buys",
                    "insider_sales",
                    "large_buys",
                ),
                x[-1, -6:],
                strict=True,
            )
            if np.isfinite(v)
        ],
        "forecasts": [evaluate(days[63:], prices[63:], x, h) for h in HORIZONS],
    }


def report(snapshot):
    audit = sessions.audit([row[0] for row in snapshot.rows], snapshot.fetched_at)
    rows = snapshot.rows[audit["contiguous_start"] :][-1260:]
    if len(rows) < MIN_CLOSES:
        return {
            "status": "insufficient_history",
            "required": MIN_CLOSES,
            "available": len(rows),
        }
    if snapshot.retry_after or audit["stale_sessions"] or audit["unexpected_count"]:
        return {"status": "stale"}
    chart = public_data.daily_chart(snapshot.symbol)
    days = [r[0] for r in rows]
    filings = disclosures.filings(snapshot.symbol, snapshot.fetched_at)
    aux = np.column_stack((supplements(days, chart), filing_features(days, filings)))
    extra = tuple(tuple(float(v) if isfinite(v) else None for v in row) for row in aux)
    if not _lock.acquire(timeout=2):
        return {"status": "busy"}
    try:
        return _fit(
            snapshot.symbol, snapshot.source, snapshot.return_basis, rows, extra
        )
    finally:
        _lock.release()
