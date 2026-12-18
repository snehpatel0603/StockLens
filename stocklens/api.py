"""Online-only research API. No CSV/demo or SQLite lookup on any request path."""

from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import research, valuation, yahoo

ROOT = Path(__file__).parent
app = FastAPI(title="StockLens", version="2.0")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.exception_handler(yahoo.ProviderError)
async def provider_error(request, exc):
    headers = (
        {"Retry-After": str(exc.retry_after)}
        if isinstance(exc, yahoo.Throttled)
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


@app.get("/")
def home():
    return FileResponse(ROOT / "index.html")


@app.get("/api/search")
def search(q: str = Query(min_length=1, max_length=80)):
    """Find USD equity candidates by ticker or company. Confirm the ticker before valuation."""
    if not q.strip():
        raise HTTPException(422, "Enter a ticker or company.")
    return yahoo.search(q)


@app.get("/api/quote/{symbol}")
def quote(symbol: str):
    """Latest available close and optional delayed regular-market observation."""
    return research.quote(yahoo.market(symbol))


@app.get("/api/research/{symbol}")
def analyze(
    symbol: str,
    horizon: int = Query(252, ge=1, le=2520),
    risk_free_rate: float = Query(0, ge=-0.05, le=0.50),
):
    """On-demand per-ticker analysis. Risk-free rate is effective annual, in decimals."""
    return research.report(yahoo.market(symbol), horizon, risk_free_rate)


@app.post("/api/valuation/{symbol}")
def value(symbol: str, assumptions: valuation.Assumptions, as_of: date | None = None):
    """Recalculate one scenario using the closing share price, independent of ML."""
    snapshot = research.quote(yahoo.market(symbol))
    if not snapshot["as_of"] or (as_of and as_of != snapshot["as_of"]):
        raise HTTPException(409, "No matching close. Refresh the research data first.")
    return {
        "symbol": snapshot["symbol"],
        "source": snapshot["source"],
        "retry_after": snapshot["retry_after"],
        "as_of": snapshot["as_of"],
        **valuation.calculate(assumptions, snapshot["last_close"]),
    }
