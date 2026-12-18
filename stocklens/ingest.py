import argparse
import csv
from datetime import date, timedelta
from random import Random

from .store import replace


def sample(seed):
    rng = Random(seed)
    price = 100.0
    day = date(2014, 1, 1)
    while day < date(2025, 1, 1):
        if day.weekday() < 5:
            price *= 1 + rng.gauss(0.0004, 0.012)
            yield day.isoformat(), round(price, 2), round(price, 2)
        day += timedelta(days=1)


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("demo")
    ingest = commands.add_parser("csv")
    for field in ("symbol", "name", "source", "file"):
        ingest.add_argument(field)
    args = parser.parse_args()
    if args.command == "demo":
        for seed, symbol, name in [
            (1, "DEMO", "Demo Robotics"),
            (2, "TESTX", "Example Energy"),
        ]:
            replace(symbol, name, "Synthetic weekdays", sample(seed), synthetic=True)
    else:
        with open(args.file, encoding="utf-8-sig", newline="") as f:
            replace(
                args.symbol,
                args.name,
                args.source,
                (
                    (r["date"], r["close"], r["adjusted_close"])
                    for r in csv.DictReader(f)
                ),
            )


if __name__ == "__main__":
    main()
