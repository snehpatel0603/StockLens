import sqlite3
from datetime import date

import numpy as np
import pytest
from fastapi.testclient import TestClient

from stocklens import feeds, model, store, yahoo
from stocklens.api import app
from stocklens.ingest import sample
from stocklens.research import annualized


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("STOCKLENS_DB", str(tmp_path / "test.sqlite"))
    return TestClient(app)


def test_local_fixture_is_never_used_by_online_research(client, monkeypatch):
    store.replace("TEST", "Example Co", "fixture", sample(4), synthetic=True)
    assert store.search("example")[0]["symbol"] == "TEST"

    def offline(*args):
        raise yahoo.ProviderError("Provider unavailable")

    monkeypatch.setattr(feeds, "market", offline)
    assert client.get("/api/research/TEST").status_code == 502
    assert client.get("/").status_code == 200


def test_snapshot_atomic(client):
    bar = ("2024-02-29", 125, 100)
    for _ in range(2):
        store.replace("T", "Co", "fixture", [bar])
    with pytest.raises(sqlite3.IntegrityError):
        store.replace("T", "Co", "fixture", [bar, bar])
    with pytest.raises(ValueError):
        store.replace("T", "Co", "fixture", [("2024-03-01", 5, float("nan"))])
    assert store.history("T") == [bar]


def test_calendar():
    days = [date(2023, 2, 28), date(2024, 2, 29)]
    assert annualized(days, [100, 110], 1) == pytest.approx(0.1, abs=0.001)
    assert annualized([date(2023, 1, 1), days[-1]], [100, 110], 1) is None


def test_holdout_is_purged():
    sizes = []

    class Spy(model.Ridge):
        def fit(self, x, y):
            sizes.append(len(y))
            return super().fit(x, y)

    report = model.evaluate(np.ones(600), Spy)
    assert report["mae"] == report["zero_return_mae"] == 0
    # Each fit sees only labels strictly before the first scored origin.
    selection, calibration, test = model._splits(600)
    assert not len(calibration)
    boundaries = [*selection[:: model.FOLD_WINDOWS], test[0]]
    assert sizes == [origin - model.HORIZON for origin in boundaries]
