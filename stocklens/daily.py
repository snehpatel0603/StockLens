"""One bounded unit of work per authenticated scheduler request."""

import logging
import os
from datetime import UTC, datetime, timedelta

import httpx
import jwt
from fastapi import HTTPException

from . import alpaca, feeds, forecast, groq, sessions, tracker, yahoo

CORE = [
    "SPY",
    "QQQ",
    "DIA",
    "IWM",
    "AAPL",
    "MSFT",
    "NVDA",
    "GOOGL",
    "AMZN",
    "META",
    "AVGO",
    "AMD",
    "ORCL",
    "CRM",
    "PANW",
    "CIBR",
    "TSLA",
    "COST",
    "WMT",
    "HD",
    "MCD",
    "KO",
    "PG",
    "PEP",
    "NKE",
    "JPM",
    "BAC",
    "V",
    "MA",
    "BRK-B",
    "GS",
    "UNH",
    "JNJ",
    "LLY",
    "ABBV",
    "MRK",
    "XOM",
    "CVX",
    "COP",
    "CAT",
    "GE",
    "MMM",
    "UPS",
    "DIS",
    "NFLX",
    "T",
    "VZ",
    "NEE",
    "PLD",
    "LIN",
]
ISSUER = "https://token.actions.githubusercontent.com"
AUD = "stocklens-daily"
WORKFLOW = "snehpatel0603/StockLens/.github/workflows/score.yml@refs/heads/main"
_keys = jwt.PyJWKClient(ISSUER + "/.well-known/jwks", timeout=8)
_log = logging.getLogger("uvicorn.error")


def authorize(header):
    token = header.removeprefix("Bearer ")
    if token and token != header and len(token) < 16384:
        try:
            key = _keys.get_signing_key_from_jwt(token)
            claims = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=AUD,
                issuer=ISSUER,
                options={"require": ["iat", "exp", "nbf"]},
            )
            if (
                claims.get("workflow_ref") == WORKFLOW
                and claims.get("ref") == "refs/heads/main"
                and claims.get("repository") == "snehpatel0603/StockLens"
                and claims.get("event_name") in {"schedule", "workflow_dispatch"}
            ):
                return
        except jwt.PyJWTError:
            pass
    raise HTTPException(403, "Scheduled workflow only.")


def session_day(now):
    day = now.astimezone(yahoo.NY).date()
    if sessions.latest_close(now - timedelta(minutes=45)) == day:
        return day
    return None


def process(job, day):
    provider = alpaca if job["personal"] else feeds
    snap = provider.market(job["symbol"])
    if (
        snap.symbol != job["symbol"]
        or not snap.rows
        or snap.rows[-1][0] != day
        or snap.retry_after
    ):
        return False
    report = forecast.report(snap)
    if report["status"] != "ok" or report["as_of"] != day:
        return False
    if not any(f["status"] == "ok" for f in report["forecasts"]):
        return False
    recorded = tracker.record(snap, report)
    if recorded["status"] != "ok":
        return False
    # Up to four recent searches per feed. No prices or private prompts go to Groq.
    if job["priority"] <= 4:
        try:
            context = groq.report(snap.symbol)
            if context["status"] == "ok":
                tracker.experiment(snap, report, context)
        except (httpx.HTTPError, yahoo.ProviderError, KeyError, ValueError, TypeError):
            _log.warning("Daily AI comparison skipped")
    return True


def step():
    day = session_day(datetime.now(UTC))
    if day is None:
        return {"state": "closed"}
    if not tracker.enabled():
        raise HTTPException(503, "Tracker unavailable")
    owner = all(
        os.getenv(k, "").strip() for k in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY")
    )
    payload = {"day": day.isoformat(), "owner_feed": owner, "core": CORE}
    job = tracker.rpc("claim", payload, daily=True)
    if job.get("state") == "done":
        return job
    try:
        if process(job, day) and tracker.rpc(
            "complete", {"day": day.isoformat(), **job}, daily=True
        ):
            return {"state": "saved"}
    except (
        httpx.HTTPError,
        yahoo.ProviderError,
        KeyError,
        ValueError,
        TypeError,
        RuntimeError,
    ) as exc:
        _log.warning("Daily forecast skipped (%s)", type(exc).__name__)
    return {"state": "deferred"}
