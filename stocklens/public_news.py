"""Credential-free public headlines, isolated from personal news and its cache."""

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import lru_cache
from html import unescape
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


def page_records(page, code, now):
    table = re.search(r'id="news-table"[^>]*data-ticker="([^"]+)"', page)
    if not table or table[1].replace("-", ".") != code:
        raise ValueError
    name = re.search(r"<title>[^<]+? - ([^<]+?) Stock Price", page)
    company = (
        re.sub(
            r" (Inc|Corp|Ltd|PLC|Co|Corporation)\.?$",
            "",
            unescape(name[1]),
            flags=re.IGNORECASE,
        )
        if name
        else ""
    )
    day = None
    body = page[table.end() :].split("</table>", 1)[0]
    for row in body.split("data-news-row")[1:51]:
        date_cell = re.search(r"<td[^>]*>\s*([^<]+?)\s*</td>", row)
        if not date_cell:
            day = None
            continue
        try:
            parts = date_cell[1].split()
            if len(parts) > 1:
                day = (
                    now.astimezone(yahoo.NY).date()
                    if parts[0] == "Today"
                    else datetime.strptime(parts[0], "%b-%d-%y").date()
                )
            if day is None:
                continue
            stamp = datetime.combine(
                day, datetime.strptime(parts[-1], "%I:%M%p").time(), yahoo.NY
            )
        except (ValueError, IndexError):
            day = None
            continue
        story = re.search(r'class="tab-link-news" href="([^"]+)"[^>]*>([^<]+)</a>', row)
        if not story:
            continue
        headline = unescape(story[2]).strip()
        # The page groups related stories without supplying exclusive tags.
        # Require an explicit mention for the decision, otherwise context only.
        focused = (
            len(code) >= 3
            and re.search(r"\b" + re.escape(code) + r"\b", headline)
            or len(company) >= 5
            and re.search(r"\b" + re.escape(company) + r"\b", headline, re.IGNORECASE)
            or code == "SPY"
            and re.search(r"\bS&P 500\b", headline, re.IGNORECASE)
        )
        url = unescape(story[1])
        if url.startswith("/news/"):
            url = "https://finviz.com" + url
        publisher = re.search(r"<span>\(([^<]+)\)</span>", row)
        yield {
            "created_at": stamp.isoformat(),
            "headline": headline,
            "url": url,
            "source": unescape(publisher[1]) if publisher else "Finviz",
            "symbols": [code] if focused else [code, "context"],
        }


@lru_cache(maxsize=96)
def _feed(code, bucket):
    now = datetime.now(UTC)
    try:
        xml = public_data._get(
            "Nasdaq RSS", "https://www.nasdaq.com/feed/rssoutbound", {"symbol": code}
        )
        result = news.analyze(records(xml or ""), (code,), now)
        return {"feed": "Nasdaq RSS", "checked": now, "available": True, **result}
    except (ValueError, ElementTree.ParseError):
        pass
    try:
        page = public_data.stock_page(code)
        result = news.analyze(page_records(page, code, now), (code,), now)
        return {"feed": "Finviz", "checked": now, "available": True, **result}
    except ValueError:
        return {"checked": now, "available": False, "items": [], "pause": False}


def report(symbol):
    code = yahoo.normalize(symbol).replace("-", ".")
    with _slots:
        bucket = int(monotonic() // 600)
        with _market_lock:
            market = _feed("SPY", bucket)
        company = _feed(code, bucket)
    return {"symbol": symbol, "company": company, "market": market}
