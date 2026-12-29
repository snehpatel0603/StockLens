"""Read-only company snapshots. No provider scripts are executed."""

import json
import math
import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from html import unescape
from threading import BoundedSemaphore
from time import monotonic

import httpx

from . import public_data, yahoo

_slots = BoundedSemaphore(3)


def number(value):
    try:
        x = float(str(value).replace(",", "").strip("%$ "))
        if math.isfinite(x):
            return x
    except ValueError:
        pass
    return None


def field(page, key):
    match = re.search(r"(?:^|[,{])" + key + r':(?:"([^"]*)"|([^,}]+))', page)
    return (match[1] or match[2]) if match else None


def summary(page, symbol, today):
    quote = re.search(r"quote:\{([^{}]{1,1000})\}", page)
    if not quote or field(quote[1], "uid") != symbol.replace("-", "."):
        return {}
    day = date.fromisoformat(field(quote[1], "td") or "")
    if not timedelta() <= today - day <= timedelta(days=7):
        return {}
    page = page[quote.end() :].split(",description:", 1)[0]
    page = page[page.rfind(",marketCap:") :]
    dividend = re.search(r"\(([\d.]+)%\)", field(page, "dividend") or "")
    result = {
        "source": "Stock Analysis",
        "as_of": day,
        "low": number(field(quote[1], "l52")),
        "high": number(field(quote[1], "h52")),
        "cap": field(page, "marketCap"),
        "cap_growth": number(field(page, "marketCapGrowth")),
        "revenue_growth": number(field(page, "revenueGrowth")),
        "eps_growth": number(field(page, "epsGrowth")),
        "eps": number(field(page, "eps")),
        "pe": number(field(page, "peRatio")),
        "forward": number(field(page, "forwardPE")),
        "yield": number(dividend[1]) if dividend else None,
    }
    try:
        event = datetime.strptime(field(page, "earningsDate") or "", "%b %d, %Y").date()
        result["earnings_date"] = event
        result["estimated"] = "Est." in (field(page, "earningsDateLabel") or "")
    except ValueError:
        pass
    return result


def segment(page, symbol):
    """Only use the named Peers row and the quoted company's industry."""
    if f'"ticker":"{symbol}"' not in page:
        return {}
    category = re.search(
        r'<a\s+href="[^"]*f=industry_[^"]+"[^>]{0,300}title="([^"]{1,100})"', page
    )
    if not category:
        return {}
    industry = unescape(category[1]).strip()
    if (
        not industry
        or "fund" in industry.lower()
        or industry in {"ETF", "Shell Companies"}
    ):
        return {}
    links = re.search(r'href="/screener\?t=([A-Z0-9.,-]{1,400})">Peers</a>', page)
    peers = []
    if links and links[1].split(",")[0].replace(".", "-") == symbol:
        tickers = set(links[1].split(",")[1:])
        for code, name, group in re.findall(
            r'data-boxover-ticker="([^"]+)" data-boxover-company="([^"]+)" data-boxover-industry="([^"]+)"',
            page[links.end() : links.end() + 24000],
        ):
            ticker = code.replace(".", "-")
            if (
                code in tickers
                and ticker != symbol
                and yahoo.SYMBOL.fullmatch(ticker)
                and unescape(group).strip() == industry
            ):
                peers.append({"symbol": ticker, "name": unescape(name)[:70]})
                tickers.remove(code)
                if len(peers) == 3:
                    break
    return {"industry": industry, "peers": peers}


def finviz(page, symbol, today):
    if f'"ticker":"{symbol}"' not in page:
        return {}, []
    results = {}
    stamp = re.search(r'"lastDate":(\d{8})', page)
    if stamp:
        day = datetime.strptime(stamp[1], "%Y%m%d").date()
        if 0 <= (today - day).days <= 7:
            fields = {}
            for row in page.split('class="snapshot-td-label">')[1:]:
                key, _, val = row.partition('class="snapshot-td-content">')
                if val:
                    fields[re.sub("<[^>]*>", "", key.split("</div>", 1)[0]).strip()] = (
                        re.sub("<[^>]*>", " ", val.split("</td>", 1)[0]).strip()
                    )

            def read(key):
                return number((fields.get(key) or "-").split()[0])

            yield_match = re.search(r"([\d.]+)%", fields.get("Dividend Est.", ""))
            results = {
                "source": "Finviz",
                "as_of": day,
                "pe": read("P/E"),
                "forward": read("Forward P/E"),
                "cap": fields.get("Market Cap"),
                "revenue_growth": read("Sales Y/Y TTM"),
                "eps_growth": read("EPS Y/Y TTM"),
                "eps": read("EPS (ttm)"),
                "low": read("52W Low"),
                "high": read("52W High"),
                "yield": number(yield_match[1]) if yield_match else None,
            }
    rows = {}
    for item in re.findall(
        r'\{[^{}]{0,150}"eventType":"chartEvent/earnings"[^{}]{0,600}\}', page
    ):
        try:
            record = json.loads(item)
            day = datetime.fromtimestamp(record["dateTimestamp"], yahoo.NY).date()
            if day <= today and number(record["epsActual"]) is not None:
                rows[day] = {
                    "date": day,
                    "actual": number(record["epsActual"]),
                    "estimate": number(record.get("epsEstimate")),
                }
        except (KeyError, ValueError, TypeError, OverflowError, OSError):
            continue
    return results, [rows[d] for d in sorted(rows, reverse=True)[:4]]


def nasdaq(data, symbol, today):
    if str(data["symbol"]).upper().replace(".", "-") != symbol:
        return []
    rows = []
    for row in data["earningsSurpriseTable"]["rows"][:4]:
        day = datetime.strptime(row["dateReported"], "%m/%d/%Y").date()
        if day <= today:
            rows.append(
                {
                    "date": day,
                    "actual": number(row.get("eps")),
                    "estimate": number(row.get("consensusForecast")),
                }
            )
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def fetch(url):
    response = yahoo.HTTP.get(url, timeout=5, follow_redirects=False)
    response.raise_for_status()
    return response.text


_ERRORS = (
    httpx.HTTPError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
    IndexError,
    OverflowError,
)


@lru_cache(maxsize=256)
def _facts(symbol, today, bucket):
    info = {}
    rows = []
    via = None
    code = symbol.replace("-", ".").lower()
    try:
        info = summary(
            fetch(f"https://stockanalysis.com/stocks/{code}/"), symbol, today
        )
    except _ERRORS:
        pass
    try:
        page = public_data.stock_page(symbol)
        backup, rows = finviz(page, symbol, today)
        info = info or backup
        if backup:
            info.update(segment(page, symbol))
        if rows:
            via = "Finviz"
    except _ERRORS:
        pass
    if not rows:
        try:
            body = fetch(
                f"https://api.nasdaq.com/api/company/{symbol}/earnings-surprise"
            )
            rows = nasdaq(json.loads(body)["data"], symbol, today)
            if rows:
                via = "Nasdaq"
        except _ERRORS:
            pass
    if not (0 < (info.get("low") or 0) <= (info.get("high") or 0)):
        info["low"] = info["high"] = None
    return {
        **info,
        "symbol": symbol,
        "quarters": rows,
        "quarter_source": via,
        "today": today,
    }


def facts(symbol):
    symbol = yahoo.normalize(symbol)
    with _slots:
        return _facts(symbol, datetime.now(yahoo.NY).date(), int(monotonic() // 1800))
