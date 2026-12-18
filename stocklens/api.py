from bisect import bisect_right
from datetime import date
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from . import model, store

app = FastAPI(title="StockLens")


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


@app.get("/")
def home():
    return FileResponse(Path(__file__).with_name("index.html"))


@app.get("/api/search")
def search(q: str = ""):
    return store.search(q.strip())


@app.get("/api/research/{symbol}")
def research(symbol: str):
    symbol = symbol.upper()
    asset = next((r for r in store.search(symbol) if r["symbol"] == symbol), None)
    if not asset:
        raise HTTPException(404, "No imported history for this ticker")
    rows = store.history(symbol)
    days = [date.fromisoformat(r[0]) for r in rows]
    p = np.array([r[2] for r in rows])
    return {
        **asset,
        "as_of": days[-1],
        "last_close": rows[-1][1],
        "currency": "USD",
        "annualized": {n: annualized(days, p, n) for n in range(1, 11)},
        "drawdown": float(p[-1] / p.max() - 1),
        "model": model.evaluate(p),
    }
