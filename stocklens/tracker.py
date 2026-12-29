"""First-issued forecast ledger. No browser-provided prices, labels or identity."""

import logging
import os
from datetime import UTC, datetime, timedelta
from statistics import mean, stdev
from threading import Lock
from time import monotonic

import httpx

from . import (
    accounts,
    alpaca,
    company,
    feeds,
    learning,
    news,
    public_data,
    public_news,
    sessions,
    yahoo,
)

VERSION = "calendar-v2"
_log = logging.getLogger("uvicorn.error")
_gate = Lock()
_next = 0


def enabled():
    return bool(accounts.settings() and os.getenv("STOCKLENS_TRACKER_KEY"))


def rpc(operation, payload, *, daily=False):
    url, key = accounts.settings()
    response = accounts.HTTP.post(
        url + "/rest/v1/rpc/" + ("stocklens_daily" if daily else "stocklens_tracker"),
        headers={
            "apikey": key,
            "x-stocklens-tracker": os.environ["STOCKLENS_TRACKER_KEY"],
        },
        json={"operation": operation, "payload": payload},
        timeout=5,
    )
    response.raise_for_status()
    return response.json()


def screen(snapshot, f, now):
    """Mirror the dashboard's financial rules at the anchor close, before news."""
    prices = [r[2] for r in snapshot.rows[-200:]]
    price = snapshot.rows[-1][1]
    prices = [v / prices[-1] * price for v in prices]
    rows = f.get("quarters", [])
    results = [
        r["actual"] - r["estimate"]
        for r in rows
        if r.get("actual") is not None and r.get("estimate") is not None
    ]
    fresh = bool(rows and (now - rows[0]["date"]).days <= 150)
    misses = sum(x < 0 for x in results)
    growth = (f.get("eps_growth") or 0, f.get("revenue_growth") or 0)
    if (
        price <= mean(prices)
        or mean(prices[-50:]) <= mean(prices)
        or (f.get("eps") is not None and f["eps"] <= 0)
        or max(growth) < 0
        or (fresh and misses >= 3)
    ):
        return "No Buy"
    pe, forward = f.get("pe") or 0, f.get("forward") or 0
    high, low = f.get("high") or 0, f.get("low") or 0
    event = f.get("earnings_date")
    if (
        not f.get("as_of")
        or (now - f["as_of"]).days > 7
        or min(growth) <= 0
        or not fresh
        or len(results) != 4
        or sum(x > 0 for x in results) < 2
        or misses > 1
        or not (0 < forward <= min(30, pe * 1.1))
        or not (0 < low * 1.02 < price < high * 0.98)
        or (event and 0 <= (event - now).days <= 7)
    ):
        return "Wait"
    scale = 1 + stdev(prices[i] / prices[i - 1] - 1 for i in range(-20, 0)) / 2
    center = mean(prices[-20:])
    return "Buy" if center / scale <= price <= center * scale else "Wait"


def verdict(snapshot):
    f = company.facts(snapshot.symbol)
    decision = screen(snapshot, f, datetime.now(yahoo.NY).date())
    if decision == "Buy":
        provider = news if snapshot.source.startswith("Alpaca ") else public_news
        info = provider.report(snapshot.symbol)
        if any(info[k].get("pause") for k in ("company", "market")):
            return "Wait"
    return decision


def summary(rows):
    completed = [r for r in rows if r["actual"] is not None]
    pending = [r for r in rows if r["actual"] is None]
    metrics = []
    for h in (7, 30, 90):
        sample = [r for r in completed if r["horizon"] == h]
        if not sample:
            continue
        matched = [r for r in sample if r["spy"] is not None]
        metrics.append(
            {
                "days": h,
                "count": len(sample),
                "accuracy": mean(
                    (r["probability"] > 0.5) == (r["actual"] > 0) for r in sample
                ),
                "mae": mean(abs(r["actual"] - r["estimate"]) for r in sample),
                "flat_mae": mean(abs(r["actual"]) for r in sample),
                "brier": mean(
                    (r["probability"] - (r["actual"] > 0)) ** 2 for r in sample
                ),
                "matched": len(matched),
                "excess": mean(r["actual"] - r["spy"] for r in matched)
                if matched
                else None,
            }
        )
    signals = []
    for label in ("Buy", "Wait", "No Buy"):
        values = [r["actual"] for r in completed if r["verdict"] == label]
        if values:
            signals.append(
                {
                    "label": label,
                    "count": len(values),
                    "hits": sum(
                        v > 0.02
                        if label == "Buy"
                        else v < -0.02
                        if label == "No Buy"
                        else abs(v) <= 0.02
                        for v in values
                    ),
                }
            )
    return {
        "status": "ok",
        "version": VERSION,
        "pending": len(pending),
        "completed": len(completed),
        "next": min((r["target"] for r in pending), default=None),
        "metrics": metrics,
        "signals": signals,
        "latest": [
            {
                k: r[k]
                for k in (
                    "origin",
                    "target",
                    "horizon",
                    "estimate",
                    "verdict",
                    "actual",
                    "spy",
                    "issued",
                )
            }
            for r in pending[:3] + completed[:6]
        ],
    }


def payload_for(snapshot, report):
    return {
        "symbol": snapshot.symbol,
        "source": snapshot.source,
        "basis": snapshot.return_basis,
        "version": VERSION,
        "origin": report["as_of"].isoformat(),
        "close": report["close"],
        "forecasts": [
            {
                "days": r["days"],
                "target": r["target"].isoformat(),
                "estimated_return": r["estimated_return"],
                "positive_probability": r["positive_probability"],
            }
            for r in report["forecasts"]
            if r["status"] == "ok"
        ],
    }


def record(snapshot, report):
    if not enabled():
        return {"status": "disabled"}
    payload = payload_for(snapshot, report)
    try:
        payload["verdict"] = verdict(snapshot)
        rows = rpc("record", payload)
        if not any(r["origin"] == payload["origin"] for r in rows):
            return {"status": "unavailable"}
        summary_data = summary(rows)
        summary_data["learning"] = [
            learning.apply(
                learning.calibrated(
                    [(r, None) for r in rows], r["horizon"], payload["origin"]
                ),
                r,
            )
            for r in rows
            if r["origin"] == payload["origin"] and r["close_price"] == payload["close"]
        ]
        return summary_data
    except (httpx.HTTPError, ValueError, TypeError, KeyError, yahoo.ProviderError):
        _log.warning("Forecast tracking unavailable")
        return {"status": "unavailable"}


def realized(snapshot, item):
    if (
        not snapshot
        or snapshot.source != item["source"]
        or snapshot.return_basis != item["basis"]
        or snapshot.symbol != item["symbol"]
    ):
        return None
    values = {d.isoformat(): v for d, _, v in snapshot.rows}
    if item["origin"] in values and item["target"] in values:
        # Use the same adjustment vintage at both endpoints, including across splits.
        return values[item["target"]] / values[item["origin"]] - 1
    return None


def benchmark(spy, dividends, item):
    start, end = item["origin"], item["target"]
    if start not in spy or end not in spy:
        return None
    growth = spy[end] / spy[start]
    if item["basis"] == "total":
        if dividends is None:
            return None
        for day, value in dividends.items():
            if start < day <= end:
                if day not in spy:
                    return None
                growth *= 1 + value / spy[day]
    return growth - 1


def spy_series(now):
    snapshot = public_data.delayed_market("SPY", now)
    if not snapshot:
        return {}, None
    prices = {d.isoformat(): v for d, _, v in snapshot.rows}
    chart = public_data.daily_chart("SPY") or {}
    dividends = {}
    for event in chart.get("chartEvents", []):
        if event.get("eventType") == "chartEvent/dividends":
            day = yahoo._day(event["dateTimestamp"]).isoformat()
            dividends[day] = float(event["ordinary"]) + float(event.get("special") or 0)
    return prices, dividends or None


def load(symbol, source, now):
    if source.startswith("Alpaca "):
        return alpaca.market(symbol)
    if source == "Finviz":
        return public_data.delayed_market(symbol, now)
    if source == "Nasdaq":
        return public_data.market(symbol, now)
    return feeds.market(symbol)


def settle(*, scheduled=False):
    """Run a bounded batch with no caller-supplied symbols or prices."""
    global _next
    if not enabled() or not _gate.acquire(blocking=False):
        return
    try:
        if not scheduled and monotonic() < _next:
            return
        _next = monotonic() + 900
        now = datetime.now(UTC)
        through = sessions.latest_close(now - timedelta(minutes=30))
        due = rpc("due", {"through": through.isoformat()})
        if not due:
            return 0
        try:
            prices, dividends = spy_series(now)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, yahoo.ProviderError):
            prices, dividends = {}, None
        snapshots = {}
        results = []
        for item in due:
            key = item["symbol"], item["source"]
            if item["actual"] is None and key not in snapshots:
                try:
                    snapshots[key] = load(*key, now)
                except yahoo.ProviderError:
                    snapshots[key] = None
            results.append(
                {
                    "id": item["id"],
                    "actual": realized(snapshots.get(key), item),
                    "spy": benchmark(prices, dividends, item),
                }
            )
        rpc("settle", {"results": results})
        return len(results)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, yahoo.ProviderError):
        _log.warning("Forecast scoring unavailable")
    finally:
        _gate.release()


def compare(control, variant, anchor=None):
    """Use one common realized return, only for predictions issued together."""
    matched = []
    first = {(r["origin"], r["target"], r["horizon"]): r for r in control}
    for b in variant:
        a = first.get((b["origin"], b["target"], b["horizon"]))
        if not a or a["close_price"] != b["close_price"]:
            continue
        elapsed = datetime.fromisoformat(a["issued"]) - datetime.fromisoformat(
            b["issued"]
        )
        if abs(elapsed.total_seconds()) > 120:
            continue
        matched.append((a, b))
    results = []
    for days in (7, 30, 90):
        pairs = [(a, b) for a, b in matched if a["horizon"] == days]
        if not pairs:
            continue
        closed = [(a, b) for a, b in pairs if a["actual"] is not None]
        a, b = max(pairs, key=lambda pair: pair[0]["origin"])
        profile = None
        if (
            anchor
            and a["origin"] == anchor["origin"]
            and a["close_price"] == anchor["close"]
        ):
            profile = learning.apply(
                learning.calibrated(pairs, days, a["origin"], news=True), a, b
            )
        results.append(
            {
                "days": days,
                "origin": a["origin"],
                "learning": profile,
                "base": a["estimate"],
                "adjusted": b["estimate"],
                "scored": len(closed),
                "pending": len(pairs) - len(closed),
                "base_error": mean(abs(i["estimate"] - i["actual"]) for i, j in closed)
                if closed
                else None,
                "adjusted_error": mean(
                    abs(j["estimate"] - i["actual"]) for i, j in closed
                )
                if closed
                else None,
            }
        )
    return results


def experiment(snapshot, report, context):
    if not enabled():
        return None
    # Freeze a fresh matched control even if the main ledger predates AI availability.
    control = payload_for(snapshot, report)
    control["version"] = VERSION + "-paired-v1-" + context["model"]
    direction = {"positive": 1, "negative": -1, "neutral": 0}[context["tone"]]
    forecasts = []
    for f in control["forecasts"]:
        # A deliberately small, unvalidated news effect that decays by horizon.
        shift = direction * {7: 0.0025, 30: 0.0015, 90: 0.0005}[f["days"]]
        forecasts.append(
            {
                **f,
                "estimated_return": max(-1.0, f["estimated_return"] + shift),
                "positive_probability": min(
                    1.0, max(0.0, f["positive_probability"] + 4 * shift)
                ),
            }
        )
    try:
        a = rpc("record", control)
        b = rpc(
            "record",
            {
                **control,
                "version": control["version"] + "-news",
                "forecasts": forecasts,
            },
        )
        return compare(a, b, control)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        _log.warning("AI comparison unavailable")
        return None
