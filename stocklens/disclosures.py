"""Public Form 4 transactions listed by Finviz, keyed by disclosure time."""

import re
from datetime import datetime, timedelta
from html import unescape

from . import public_data, yahoo

LARGE_BUY = 1_000_000
SEC = re.compile(
    r"https?://www\.sec\.gov(/Archives/edgar/data/\d+/\d{10}(\d{2})\d{6}/[\w./-]+\.xml)"
)


def parse(page, symbol, now):
    if f'"ticker":"{symbol}"' not in page or "Insider Trading</th>" not in page:
        return None
    seen = set()
    records = []
    for fragment in page.split('<tr class="fv-insider-row')[1:]:
        cells = re.findall(
            r"<td\b[^>]*>(.*?)</td>", fragment.split("</tr>", 1)[0], re.DOTALL
        )
        if len(cells) != 9:
            continue
        name, role, trade, action, _, shares, value, _, filed = [
            unescape(re.sub("<[^>]+>", "", cell)).strip() for cell in cells
        ]
        if action not in ("Buy", "Sale"):
            continue
        link = SEC.search(cells[-1])
        if not link or ".." in link[1]:
            continue
        try:
            date = datetime.strptime(trade, "%b %d '%y").date()
            stamp = datetime.strptime(
                "20" + link[2] + " " + filed, "%Y %b %d %I:%M %p"
            ).replace(tzinfo=yahoo.NY)
            quantity = int(shares.replace(",", ""))
            dollars = int(value.replace(",", ""))
        except ValueError:
            continue
        if min(quantity, dollars) <= 0 or date > stamp.date() or stamp > now:
            continue
        key = (link[1], name, date, action, quantity, dollars)
        if key in seen:
            continue
        seen.add(key)
        records.append(
            {
                "name": name,
                "role": role,
                "traded": date,
                "filed": stamp,
                "action": action,
                "shares": quantity,
                "value": dollars,
                "large_buy": action == "Buy" and dollars >= LARGE_BUY,
                "url": "https://www.sec.gov" + link[1],
            }
        )
    return sorted(records, key=lambda row: row["filed"], reverse=True)


def filings(symbol, now):
    return parse(public_data.stock_page(symbol), symbol, now)


def report(symbol):
    symbol = yahoo.normalize(symbol)
    now = datetime.now(yahoo.NY)
    records = filings(symbol, now)
    items = [r for r in records or () if r["filed"] >= now - timedelta(days=90)]
    return {
        "symbol": symbol,
        "available": records is not None,
        "items": items,
        "large_threshold": LARGE_BUY,
        "checked": now,
    }
