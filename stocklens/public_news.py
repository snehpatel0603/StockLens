"""Credential-free Nasdaq syndication, isolated from personal news and its cache."""

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import lru_cache
from threading import BoundedSemaphore, Lock
from time import monotonic
from xml.etree import ElementTree

from . import news, public_data, yahoo

_slots = BoundedSemaphore(3)
_market_lock = Lock()


def records(xml):
    if len(xml) > 1_000_000 or "<!DOCTYPE" in xml:
        raise ValueError
    channel = ElementTree.fromstring(xml).find("channel")
    if channel is None:
        raise ValueError
    for item in channel.findall("item")[:50]:
        try:
            stamp = parsedate_to_datetime(item.findtext("pubDate", ""))
        except (ValueError, TypeError, OverflowError):
            continue
        tags = item.findtext("{http://nasdaq.com/reference/feeds/1.0}tickers", "")
        yield {
            "created_at": stamp.isoformat(),
            "symbols": [
                tag.strip().upper().replace("-", ".")
                for tag in tags.split(",")
                if tag.strip()
            ],
            "headline": item.findtext("title"),
            "url": item.findtext("link"),
            "source": item.findtext("{http://purl.org/dc/elements/1.1/}creator")
            or "Nasdaq",
        }


@lru_cache(maxsize=96)
def _feed(code, bucket):
    now = datetime.now(UTC)
    try:
        xml = public_data._get(
            "Nasdaq RSS", "https://www.nasdaq.com/feed/rssoutbound", {"symbol": code}
        )
        result = news.analyze(records(xml or ""), (code,), now)
        return {"checked": now, "available": True, **result}
    except (ValueError, ElementTree.ParseError):
        return {"checked": now, "available": False, "items": [], "pause": False}


def report(symbol):
    code = yahoo.normalize(symbol).replace("-", ".")
    with _slots:
        bucket = int(monotonic() // 600)
        with _market_lock:
            market = _feed("SPY", bucket)
        company = _feed(code, bucket)
    return {"symbol": symbol, "company": company, "market": market}
