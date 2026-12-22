"""Public search and snapshot routing. No credentials from private accounts."""

import math
from collections import OrderedDict
from dataclasses import replace
from datetime import UTC, datetime
from functools import lru_cache
from threading import Lock
from time import monotonic

from . import backup, public_data
from .yahoo import ProviderError, normalize

_locks = [Lock() for _ in range(16)]
_cache_lock = Lock()
_recent = OrderedDict()


@lru_cache(maxsize=128)
def _search(query, bucket):
    results = backup.search(query)
    if not results:
        raise ProviderError(
            "No matching listing available. Try the US ticker directly.", 404
        )
    return results


def search(query):
    key = query.strip().casefold()
    with _locks[hash(key) % len(_locks)]:
        return _search(key, int(monotonic() // 1800))


def market(symbol):
    symbol = normalize(symbol)
    with _locks[hash(symbol) % len(_locks)]:
        with _cache_lock:
            prior = _recent.get(symbol)
        if prior and monotonic() - prior[0] < 300:
            return prior[1]
        result = backup.market(symbol, datetime.now(UTC))
        if result is None:
            delays = [
                public_data._until.get(source, 0) - public_data.monotonic()
                for source in ("Nasdaq", "Finviz")
            ]
            retry = max(1, math.ceil(min(delays))) if min(delays) > 0 else 60
            if prior and monotonic() - prior[0] < 3600:
                return replace(prior[1], retry_after=retry)
            if min(delays) > 0:
                raise Unavailable(retry)
            raise ProviderError(
                "No verified price history available. Check the ticker or try again later."
            )
        with _cache_lock:
            _recent[symbol] = (monotonic(), result)
            _recent.move_to_end(symbol)
            if len(_recent) > 64:
                _recent.popitem(last=False)
        return result


class Unavailable(ProviderError):
    def __init__(self, seconds):
        self.retry_after = seconds
        super().__init__(
            f"Public price feeds are temporarily unavailable. Retry in {seconds} seconds.",
            503,
        )
