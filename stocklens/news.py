"""Shared headline analysis and private Alpaca retrieval. Never log story text."""

import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

import httpx
from sklearn.feature_extraction.text import TfidfVectorizer

from . import alpaca, sentiment, yahoo

URL = "https://data.alpaca.markets/v1beta1/news"
_lock = Lock()


def link(value):
    try:
        url = urlsplit(value)
        if url.scheme == "https" and url.hostname and not url.username:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    return None


def highlights(items):
    """Select representative, distinct headlines from the already focused set."""
    candidates = [i for i, item in enumerate(items) if item["focused"]][:50]
    if len(candidates) <= 3:
        return candidates
    try:
        vectors = TfidfVectorizer(
            stop_words="english", ngram_range=(1, 2)
        ).fit_transform(items[i]["title"] for i in candidates)
    except ValueError:
        return candidates[:3]
    similarity = (vectors @ vectors.T).toarray()
    centrality = similarity.mean(axis=1)
    chosen = []
    for _ in range(3):

        def relevance(i):
            item = items[candidates[i]]
            repeated = max((similarity[i, j] for j in chosen), default=0)
            tone = item["tone"]
            novel = tone in ("Bullish", "Bearish") and all(
                items[candidates[j]]["tone"] != tone for j in chosen
            )
            return centrality[i] + 0.12 * novel - 0.55 * repeated

        chosen.append(
            max((i for i in range(len(candidates)) if i not in chosen), key=relevance)
        )
    return [candidates[i] for i in chosen]


def analyze(records, symbols, now):
    items = []
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get("symbols"), list):
            continue
        tags = {s for s in row["symbols"] if isinstance(s, str)}
        headline = row.get("headline")
        if (
            tags.isdisjoint(symbols)
            or not isinstance(headline, str)
            or not headline.strip()
        ):
            continue
        try:
            stamp = datetime.fromisoformat(row["created_at"])
            if not stamp.tzinfo or not now - timedelta(hours=24) <= stamp <= now:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        headline = " ".join(headline.split())[:400]
        items.append(
            {
                "title": headline,
                "time": stamp,
                "link": link(row.get("url")),
                "source": str(row.get("source") or "Alpaca")[:60],
                "focused": tags.issubset(symbols),
            }
        )
    unique = []
    signatures = []
    for item in sorted(items, key=lambda x: x["time"], reverse=True):
        terms = set(re.findall(r"[a-z]+", item["title"].lower()))
        if not terms or any(
            len(terms & s) / len(terms | s) >= 0.75 for s in signatures
        ):
            continue
        signatures.append(terms)
        item["tone"] = sentiment.classify(item["title"])
        unique.append(item)
    focused = [i for i in unique if i["focused"]]
    bear = sum(i["tone"] == "Bearish" for i in focused)
    bull = sum(i["tone"] == "Bullish" for i in focused)
    return {
        "items": unique,
        "highlights": highlights(unique),
        "negative": bear,
        "positive": bull,
        "pause": bear >= 2 and bear > bull,
    }


@lru_cache(maxsize=64)
def _get(symbols, bucket):
    now = datetime.now(UTC)
    try:
        response = yahoo.HTTP.get(
            URL,
            params={
                "symbols": ",".join(symbols),
                "start": (now - timedelta(hours=24)).isoformat(),
                "sort": "desc",
                "limit": 50,
                "include_content": "false",
            },
            headers=alpaca._headers(),
            follow_redirects=False,
            timeout=5,
        )
        response.raise_for_status()
        records = response.json()["news"]
        if not isinstance(records, list):
            raise TypeError
        return {"checked": now, "available": True, **analyze(records, symbols, now)}
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return {"checked": now, "available": False, "items": [], "pause": False}


def report(symbol):
    code = yahoo.normalize(symbol).replace("-", ".")
    with _lock:
        bucket = int(monotonic() // 120)
        company = _get((code,), bucket)
        market = _get(("QQQ", "SPY"), bucket)
    return {"symbol": symbol, "company": company, "market": market}
