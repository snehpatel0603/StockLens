"""Transactional daily history snapshots. Only the importer writes to SQLite."""

import os
import re
import sqlite3
from contextlib import closing
from datetime import date
from math import isfinite


def connect():
    return sqlite3.connect(os.getenv("STOCKLENS_DB", "stocklens.sqlite"))


def replace(symbol, name, source, rows, *, synthetic=False):
    symbol = symbol.upper().strip()
    if (
        not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}", symbol)
        or not name.strip()
        or not source.strip()
    ):
        raise ValueError("Provide a ticker, company and data source")
    batch = []
    for day, close, adjusted in rows:
        day = date.fromisoformat(day)
        close, adjusted = float(close), float(adjusted)
        if day > date.today() or not all(
            isfinite(p) and p > 0 for p in (close, adjusted)
        ):
            raise ValueError(f"Invalid daily bar on {day}")
        batch.append((symbol, day.isoformat(), close, adjusted))
    if not batch:
        raise ValueError("Empty history")
    with closing(connect()) as db, db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS assets(
            symbol TEXT PRIMARY KEY, name TEXT, source TEXT, synthetic INTEGER);
        CREATE TABLE IF NOT EXISTS bars(
            symbol TEXT, day TEXT, close REAL, adjusted REAL, PRIMARY KEY(symbol,day));
        """)
        db.execute(
            "INSERT OR REPLACE INTO assets VALUES(?,?,?,?)",
            (symbol, name.strip(), source, synthetic),
        )
        db.execute("DELETE FROM bars WHERE symbol=?", (symbol,))
        db.executemany("INSERT INTO bars VALUES(?,?,?,?)", batch)


def search(query):
    with closing(connect()) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='assets'").fetchone():
            return []
        db.row_factory = sqlite3.Row
        return [
            dict(r)
            for r in db.execute(
                """
            SELECT symbol,name,source,synthetic FROM assets
            WHERE instr(lower(name),lower(?)) OR instr(symbol,upper(?))
            ORDER BY symbol=upper(?) DESC,symbol LIMIT 20
        """,
                (query, query, query),
            )
        ]


def history(symbol):
    with closing(connect()) as db:
        return db.execute(
            "SELECT day,close,adjusted FROM bars WHERE symbol=? ORDER BY day", (symbol,)
        ).fetchall()
