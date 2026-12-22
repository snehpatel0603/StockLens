"""Compute one auditable report from a single provider snapshot."""

import hashlib
import json
from bisect import bisect_right
from functools import lru_cache
from threading import BoundedSemaphore

import numpy as np

from . import entry, model, risk, sessions, valuation, yahoo

_training_slots = BoundedSemaphore(2)


def annualized(days, prices, years):
    end = days[-1]
    try:
        target = end.replace(year=end.year - years)
    except ValueError:
        target = end.replace(year=end.year - years, day=28)
    i = bisect_right(days, target) - 1
    if i < 0 or (target - days[i]).days > 7:
        return None
    return float((prices[-1] / prices[i]) ** (365.2425 / (end - days[i]).days) - 1)


@lru_cache(maxsize=32)
def _fit(symbol, version, days, adjusted, horizon=21):
    # Include every session and adjusted price so upstream revisions force a refit.
    with _training_slots:
        return model.evaluate(adjusted, days=days, horizon=horizon)


def quote(market):
    return {
        "symbol": market.symbol,
        "name": market.name,
        "source": market.source,
        "return_basis": market.return_basis,
        "currency": "USD",
        "exchange": market.exchange,
        "fetched_at": market.fetched_at,
        "quote": market.quote,
        "retry_after": market.retry_after,
        "as_of": market.rows[-1][0] if market.rows else None,
        "last_close": market.rows[-1][1] if market.rows else None,
    }


def report(
    market: yahoo.Market,
    horizon: int = 252,
    risk_free_rate: float = 0.0,
    *,
    dashboard=False,
):
    summary = quote(market)
    if not market.rows:
        return {**summary, "status": "awaiting_close"}
    days = [r[0] for r in market.rows]
    audit = sessions.audit(days, market.fetched_at)
    if audit["unexpected_count"]:
        raise yahoo.ProviderError(
            "History includes unexpected trading dates. Check the exchange calendar."
        )
    start = audit["contiguous_start"]
    adjusted = np.array([r[2] for r in market.rows])
    complete = adjusted[start:]
    latest_days = days[start:]
    history = [(day, close) for day, close, _ in market.rows]
    if market.source != "Yahoo Finance" and market.return_basis == "total":
        # Backup raw prices span splits. Rebase total returns to the last close instead.
        history = [
            (day, adj / adjusted[-1] * summary["last_close"])
            for day, _, adj in market.rows
        ]
    base = {
        **summary,
        "status": "ok",
        "history": history,
        "quality": {
            **audit,
            "rows": len(days),
            "contiguous_rows": len(complete),
            "analysis_start": latest_days[0],
            "invalid_bars": market.incomplete,
            "splits": market.splits,
            "dividends": market.dividends,
        },
        "annualized": {i: annualized(days, adjusted, i) for i in range(1, 11)},
    }
    if dashboard:
        return base
    digest = hashlib.sha256(json.dumps(market.rows, default=str).encode()).hexdigest()
    info = yahoo.cash_flow(market)
    scenario = None
    if info["status"] == "ok":
        # A transparent starting scenario, never a learned recommendation.
        assumptions = valuation.Assumptions(
            fcfe_per_share=info["fcfe_per_share"],
            growth=0.05,
            cost_of_equity=0.10,
            terminal_growth=0.02,
        )
        scenario = valuation.calculate(assumptions, summary["last_close"])

    return {
        **base,
        "snapshot_id": digest,
        "entry": entry.assess(
            complete,
            summary["last_close"],
            audit["stale_sessions"] or market.retry_after,
        ),
        "drawdown": float(complete[-1] / complete.max() - 1),
        "model": _fit(
            market.symbol, model.MODEL_VERSION, tuple(latest_days), tuple(complete)
        ),
        "weekly": _fit(
            market.symbol, model.MODEL_VERSION, tuple(latest_days), tuple(complete), 5
        ),
        "risk": risk.analyze(complete, latest_days, risk_free_rate=risk_free_rate),
        "simulation": risk.simulate(complete, horizon=horizon),
        "fundamentals": info,
        "valuation": scenario,
    }
