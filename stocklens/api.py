"""Online-only research API. No CSV/demo or SQLite lookup on any request path."""

import logging
import os
import secrets
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import date, timedelta
from pathlib import Path
from threading import Thread
from time import monotonic
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles

from . import (
    accounts,
    alpaca,
    company,
    daily,
    disclosures,
    feeds,
    forecast,
    groq,
    markets,
    news,
    public_data,
    public_news,
    research,
    sessions,
    tracker,
    valuation,
    yahoo,
)

ROOT = Path(__file__).parent


def check_feed():
    logger = logging.getLogger("uvicorn.error")
    if (
        not os.getenv("STOCKLENS_ALPACA_USER_ID")
        and len(os.getenv("STOCKLENS_PASSWORD", "").strip()) < 20
    ):
        logger.warning("Personal feed disabled. Configure a longer STOCKLENS_PASSWORD.")
        return
    try:
        snapshot = alpaca.market("MSFT")
        logger.info("Personal feed verified (%s)", snapshot.source)
        if os.getenv("STOCKLENS_ALPACA_USER_ID"):
            feed = news.report("MSFT")
            logger.info(
                "News check company=%s market=%s",
                feed["company"]["available"],
                feed["market"]["available"],
            )
            probe = alpaca.live(["MSFT"])
            if probe["open"]:
                logger.info("IEX intraday trade available: %s", bool(probe["trades"]))
    except yahoo.ProviderError as exc:
        logger.warning("Personal feed check failed. %s", str(exc))
    except Exception:  # noqa: BLE001 - keep startup diagnostics free of upstream details
        logger.warning("Personal feed check failed unexpectedly.")


@asynccontextmanager
async def lifespan(app):
    if os.getenv("STOCKLENS_PASSWORD") or os.getenv("STOCKLENS_ALPACA_USER_ID"):
        Thread(target=check_feed, daemon=True).start()
    yield


app = FastAPI(title="StockLens", version="2.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.exception_handler(yahoo.ProviderError)
async def provider_error(request, exc):
    headers = (
        {"Retry-After": str(exc.retry_after)}
        if isinstance(exc, (yahoo.Throttled, feeds.Unavailable))
        else {}
    )
    detail = str(exc)
    if isinstance(exc, yahoo.Throttled):
        if request.url.path == "/api/search":
            detail = (
                "Company lookup is unavailable. Try entering the US ticker directly."
            )
        else:
            detail = (
                "Yahoo Finance is rate limiting requests and no backup returned usable prices "
                f"for this ticker. Try again in {exc.retry_after} seconds."
            )
    return JSONResponse({"detail": detail}, status_code=exc.status, headers=headers)


@app.exception_handler(RequestValidationError)
async def invalid_input(request, exc):
    return JSONResponse(
        {"detail": "; ".join(f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors())},
        status_code=422,
    )


_basic = HTTPBasic(realm="StockLens personal")


def owner(credentials: Annotated[HTTPBasicCredentials, Depends(_basic)]):
    password = os.getenv("STOCKLENS_PASSWORD", "")
    if len(password.strip()) < 20:
        raise HTTPException(
            503, "Personal access needs a password of at least 20 characters."
        )
    if credentials.username != "owner" or not secrets.compare_digest(
        credentials.password.encode(), password.encode()
    ):
        raise HTTPException(
            401,
            "Unauthorized",
            headers={"WWW-Authenticate": 'Basic realm="StockLens personal"'},
        )


personal = FastAPI(openapi_url=None, dependencies=[Depends(owner)])
personal.add_exception_handler(yahoo.ProviderError, provider_error)
personal.add_exception_handler(RequestValidationError, invalid_input)


@personal.middleware("http")
async def prevent_storage(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


public_provider = feeds


def market(request: Request, symbol: str):
    if request.app is personal or accounts.use_alpaca(request):
        return alpaca.with_trade(alpaca.market(symbol))
    return public_provider.market(symbol)


routes = APIRouter()


@routes.get("/")
def home():
    return FileResponse(ROOT / "index.html")


@routes.get("/api/search")
def search(request: Request, q: str = Query(min_length=1, max_length=80)):
    """Find USD equity candidates by ticker or company. Confirm the ticker before valuation."""
    if not q.strip():
        raise HTTPException(422, "Enter a ticker or company.")
    if request.app is personal or accounts.use_alpaca(request):
        return public_data.search(q.strip())
    return public_provider.search(q)


@routes.get("/api/disclosures/{symbol}")
def form_four(symbol: str):
    return disclosures.report(symbol)


@routes.get("/api/public-news/{symbol}")
def syndicated_news(symbol: str):
    return public_news.report(yahoo.normalize(symbol))


@routes.get("/api/news/{symbol}")
def headlines(request: Request, symbol: str):
    if request.app is not personal and not accounts.use_alpaca(request):
        raise HTTPException(403, "Personal news requires owner access.")
    return news.report(yahoo.normalize(symbol))


@routes.get("/api/markets")
def market_strip():
    return markets.overview()


@routes.get("/api/live")
def live(request: Request, symbols: str = Query(min_length=1, max_length=800)):
    if request.app is not personal and not accounts.use_alpaca(request):
        raise HTTPException(403, "Personal feed unavailable. Sign in again.")
    tickers = symbols.split(",")
    if len(tickers) > 50:
        raise HTTPException(422, "Request up to 50 symbols.")
    return alpaca.live([yahoo.normalize(symbol) for symbol in tickers])


@routes.get("/api/quote/{symbol}")
def quote(request: Request, symbol: str, screen: bool = False):
    """Latest available close and optional delayed regular-market observation."""
    snapshot = market(request, symbol)
    result = research.quote(snapshot)
    rows = snapshot.rows
    change = None
    if rows:
        day, close, adjusted = rows[-1]
        trade = snapshot.quote
        if trade and trade["time"].astimezone(yahoo.NY).date() > day:
            if sessions.latest_close(trade["time"] - timedelta(seconds=1)) == day:
                change = trade["price"] / close - 1
        elif (
            len(rows) >= 2
            and not sessions.audit([rows[-2][0], day], snapshot.fetched_at)[
                "missing_count"
            ]
        ):
            change = adjusted / rows[-2][2] - 1
    if screen and rows:
        # Share the dashboard's exact split/return adjustments and session audit.
        dashboard = research.report(snapshot, dashboard=True)
        result["quality"] = dashboard["quality"]
        result["closes"] = [value for _, value in dashboard["history"][-200:]]
    return {**result, "session_return": change}


@routes.get("/api/facts/{symbol}")
def company_facts(symbol: str):
    return company.facts(symbol)


@routes.post("/api/context/{symbol}")
def context(request: Request, symbol: str):
    if request.headers.get("x-stocklens") != "1":
        raise HTTPException(403, "Use the StockLens application.")
    if not os.getenv("GROQ_API_KEY"):
        return {"status": "disabled"}
    snapshot = (
        alpaca.market(symbol)
        if request.app is personal or accounts.use_alpaca(request)
        else public_provider.market(symbol)
    )
    # Only the normalized symbol crosses into the public research adapter.
    result = groq.report(snapshot.symbol)
    if result["status"] != "ok":
        return result
    report = forecast.report(snapshot)
    experiment = (
        tracker.experiment(snapshot, report, result)
        if report["status"] == "ok"
        else None
    )
    return {
        **result,
        "experiment": experiment,
        "source": snapshot.source,
        "as_of": report.get("as_of"),
        "close": report.get("close"),
    }


@routes.get("/api/forecast/{symbol}")
def calendar_forecast(request: Request, symbol: str, background: BackgroundTasks):
    snapshot = (
        alpaca.market(symbol)
        if request.app is personal or accounts.use_alpaca(request)
        else public_provider.market(symbol)
    )
    report = forecast.report(snapshot)
    if report["status"] != "ok":
        return report
    if tracker.enabled():
        background.add_task(tracker.settle)
    return {**report, "tracking": tracker.record(snapshot, report)}


@app.post("/api/daily/{phase}", include_in_schema=False)
def scheduled(phase: str, request: Request):
    daily.authorize(request.headers.get("authorization", ""))
    if phase == "forecast":
        return daily.step()
    if phase == "settle":
        count = tracker.settle(scheduled=True)
        if count is None:
            raise HTTPException(503, "Scoring unavailable")
        return {"count": count}
    raise HTTPException(404, "Unknown phase")


@app.post("/api/score-due", status_code=204)
def score_due():
    # No arguments, credentials, account data or market data cross this boundary.
    tracker.settle()


@routes.get("/api/dashboard/{symbol}")
def dashboard(request: Request, symbol: str):
    snapshot = market(request, symbol)
    return {
        **research.report(snapshot, dashboard=True),
        "minutes": alpaca.intraday(snapshot.symbol)
        if snapshot.source.startswith("Alpaca ")
        else [],
    }


@routes.get("/api/research/{symbol}")
def analyze(
    request: Request,
    symbol: str,
    horizon: int = Query(252, ge=1, le=2520),
    risk_free_rate: float = Query(0, ge=-0.05, le=0.50),
):
    """On-demand per-ticker analysis. Risk-free rate is effective annual, in decimals."""
    return research.report(market(request, symbol), horizon, risk_free_rate)


@routes.post("/api/valuation/{symbol}")
def value(
    request: Request,
    symbol: str,
    assumptions: valuation.Assumptions,
    as_of: date | None = None,
):
    """Recalculate one scenario using the closing share price, independent of ML."""
    snapshot = research.quote(market(request, symbol))
    if not snapshot["as_of"] or (as_of and as_of != snapshot["as_of"]):
        raise HTTPException(409, "No matching close. Refresh the research data first.")
    return {
        "symbol": snapshot["symbol"],
        "source": snapshot["source"],
        "retry_after": snapshot["retry_after"],
        "as_of": snapshot["as_of"],
        **valuation.calculate(assumptions, snapshot["last_close"]),
    }


# Bounded, per-worker burst protection. Use the ASGI peer, never raw forwarded headers.
_budgets = OrderedDict()


def over_budget(peer, now):
    start, count = _budgets.get(peer, (now, 0))
    if now - start >= 60:
        start, count = now, 0
    _budgets[peer] = (start, count + 1)
    _budgets.move_to_end(peer)
    if len(_budgets) > 2048:
        _budgets.popitem(last=False)
    return count >= 120


@app.middleware("http")
async def account_privacy(request: Request, call_next):
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    if (
        request.client
        and request.url.path.startswith(
            (
                "/api/search",
                "/api/dashboard/",
                "/api/forecast/",
                "/api/context/",
                "/api/score-due",
                "/api/daily/",
                "/api/research/",
                "/api/disclosures/",
                "/api/public-news/",
                "/api/facts/",
                "/api/quote/",
                "/api/valuation/",
            )
        )
        and over_budget(request.client.host, monotonic())
    ):
        return JSONResponse(
            {"detail": "Too many research requests. Try again in a minute."},
            status_code=429,
            headers={"Retry-After": "60", "Cache-Control": "no-store"},
        )
    if (
        request.url.path.startswith(("/api/account", "/api/watchlist"))
        and request.method != "GET"
        and request.headers.get("x-stocklens") != "1"
    ):
        return JSONResponse(
            {"detail": "Use the StockLens application."}, status_code=403
        )
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    return response


app.include_router(accounts.routes)
app.include_router(routes)
personal.include_router(routes)
app.mount("/personal", personal)
