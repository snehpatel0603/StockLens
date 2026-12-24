"""Rebuild a small calibration layer from first-issued, settled forecasts."""

from datetime import date, datetime, time, timedelta
from statistics import mean, median
from zoneinfo import ZoneInfo


def timely(row):
    # Conservative even over holidays. Never count a forecast made after
    # the next weekday's regular trading began against the earlier close.
    origin = date.fromisoformat(row["origin"])
    issued = datetime.fromisoformat(row["issued"])
    if issued.tzinfo is None:
        return False
    local = issued.astimezone(ZoneInfo("America/New_York"))
    next_day = origin + timedelta(days=1)
    while next_day.weekday() >= 5:
        next_day += timedelta(days=1)
    return origin <= local.date() and (
        local.date() < next_day
        or (local.date() == next_day and local.time() < time(9, 30))
    )


def calibrated(pairs, days, cutoff, *, news=False):
    """Pairs contain a baseline and an optional simultaneous news variant."""
    history = {}
    for a, b in pairs:
        if a["horizon"] != days or a["actual"] is None or a["target"] >= cutoff:
            continue
        if not timely(a) or (news and not timely(b)):
            continue
        if news and a["estimate"] == b["estimate"]:
            continue
        history[a["origin"]] = (a, b)
    rows = sorted(history.values(), key=lambda pair: pair[0]["origin"])
    result = {"count": len(rows), "status": "collecting", "days": days}
    if len(rows) < 36:
        return result
    # Hold out at least twelve recent origins and a full horizon of origin dates.
    end = date.fromisoformat(rows[-1][0]["origin"])
    limit = min(rows[-12][0]["origin"], (end - timedelta(days=days)).isoformat())
    split = max((a["origin"] for a, _ in rows if a["origin"] <= limit), default=None)
    if not split:
        return result
    test = [(a, b) for a, b in rows if a["origin"] >= split]
    if len(test) < 12:
        return result
    boundary = test[0][0]["origin"]
    train = [(a, b) for a, b in rows if a["target"] < boundary]
    if (
        len(train) < 24
        or (
            date.fromisoformat(train[-1][0]["origin"])
            - date.fromisoformat(train[0][0]["origin"])
        ).days
        < days
    ):
        return result

    def clip(x, limit):
        return max(-limit, min(x, limit))

    # Shrink systematic errors toward zero. Never learn from validation labels.
    if news:
        gain = mean(
            abs(a["actual"] - a["estimate"]) - abs(a["actual"] - b["estimate"])
            for a, b in train
        )
        scale = mean(abs(b["estimate"] - a["estimate"]) for a, b in train)
        weight = max(0, min(1, gain / scale))
        delta = odds = 0
    else:
        delta = clip(median(a["actual"] - a["estimate"] for a, _ in train) / 4, 0.005)
        odds = clip(
            mean((a["actual"] > 0) - a["probability"] for a, _ in train) / 4, 0.03
        )
        weight = 0

    def improvement(a, b):
        ret = a["estimate"] + delta
        prob = a["probability"] + odds
        if news:
            ret += weight * (b["estimate"] - a["estimate"])
            prob += weight * (b["probability"] - a["probability"])
        y = a["actual"]
        return (
            abs(y - a["estimate"]) - abs(y - max(-1, ret)),
            (a["probability"] - (y > 0)) ** 2 - (min(1, max(0, prob)) - (y > 0)) ** 2,
        )

    errors, scores = zip(*(improvement(a, b) for a, b in test), strict=True)
    result.update(
        status="baseline",
        tested=len(test),
        trained=len(train),
        mae_gain=mean(errors),
        brier_gain=mean(scores),
    )
    if (
        mean(errors) > 1e-6
        and mean(scores) > 1e-6
        and sum(e > 0 for e in errors) > len(test) / 2
    ):
        result.update(status="active", shift=delta, odds=odds, weight=weight)
    return result


def apply(profile, current, variant=None):
    if profile["status"] != "active":
        return profile
    ret = current["estimate"] + profile["shift"]
    prob = current["probability"] + profile["odds"]
    if variant is not None:
        ret += profile["weight"] * (variant["estimate"] - current["estimate"])
        prob += profile["weight"] * (variant["probability"] - current["probability"])
    return {
        **profile,
        "estimate": max(-1, ret),
        "probability": max(0, min(1, prob)),
        "pause": profile["days"] == 7
        and ret < min(0, current["estimate"])
        and prob < min(0.5, current["probability"]),
    }
