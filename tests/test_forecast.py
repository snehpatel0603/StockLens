from dataclasses import replace
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from fastapi.testclient import TestClient

from stocklens import api, disclosures, forecast, public_data, sessions, yahoo

NOW = datetime(2025, 12, 18, 22, tzinfo=UTC)


def snapshot():
    days = sessions._completed(NOW)[-520:]
    rows = tuple((d, 100 + i % 13, 100 + i % 13) for i, d in enumerate(days))
    return yahoo.Market(
        "MSFT",
        "Microsoft",
        "US",
        NOW,
        None,
        rows,
        (),
        0,
        0,
        source="Finviz",
        return_basis="price",
    )


def form(action="Buy", amount="1,000,000", host="www.sec.gov"):
    return f"""<tr class="fv-insider-row is-buy"><td>Director</td><td>10% Owner</td>
    <td>Dec 08 '25</td><td><span>{action}</span></td><td>100</td><td>10,000</td>
    <td>{amount}</td><td>25,000</td><td><a href="http://{host}/Archives/edgar/data/123/000078901925000234/xslF345X06/form4.xml">Dec 10 06:08 PM</a></td></tr>"""


HEADER = '"ticker":"MSFT"<th>Insider Trading</th>'


def test_filings_validate_source_and_embargo():
    page = (
        HEADER
        + form() * 2
        + form("Sale")
        + form("Proposed Sale")
        + form("Option Exercise")
        + form(host="other.test")
    )
    assert disclosures.parse(page, "OTHER", NOW) is None
    assert disclosures.parse(page, "MSFT", NOW - timedelta(days=9)) == []
    rows = disclosures.parse(page, "MSFT", NOW)
    assert len(rows) == 2
    assert sum(r["large_buy"] for r in rows) == 1
    assert rows[0]["url"].startswith("https://www.sec.gov/")
    filed = rows[0]["filed"].date()
    data = forecast.filing_features(
        [filed + timedelta(days=d) for d in (-2, 0, 1, 90, 91)], rows
    )
    assert np.isnan(data[[0, 1, 4]]).all()
    assert data[2, 2] == 1 and data[3, 1] == pytest.approx(np.log1p(1e6))


def test_earnings_and_volume_are_as_of():
    days = [NOW.date() - timedelta(days=i) for i in reversed(range(30))]
    stamps = [int((NOW - timedelta(days=i)).timestamp()) for i in reversed(range(30))]
    events = [
        {
            "eventType": "chartEvent/earnings",
            "dateTimestamp": stamps[-2] - i * 91 * 86400,
            "epsReportedActual": 5 - i,
        }
        for i in range(5)
    ]
    chart = {
        "date": stamps,
        "close": [100] * 30,
        "volume": [10] * 29 + [20],
        "chartEvents": events,
    }
    result = forecast.supplements(days, chart)
    assert np.isnan(result[-2, 2])
    assert result[-2, 1] == pytest.approx(0.10)
    np.testing.assert_allclose(result[-1], [1, 0.14, 4])
    events[0]["epsReportedActual"] = 200
    np.testing.assert_allclose(forecast.supplements(days, chart)[:-1], result[:-1])


@pytest.mark.parametrize("span", [5, 22, 65])
def test_training_targets_always_end_before_block(span):
    ends = np.arange(400) + span
    for count, block in forecast.folds(ends):
        assert count >= 96 and max(ends[:count]) < min(block) <= ends[count]


def test_last_close_cannot_change_backtest(monkeypatch):
    monkeypatch.setattr(public_data, "stock_page", lambda symbol: "")
    s = snapshot()
    a = forecast.report(s)
    b = forecast.report(replace(s, rows=(*s.rows[:-1], (s.rows[-1][0], 130, 130))))
    assert [f["days"] for f in a["forecasts"]] == [7, 30, 90]
    assert a["forecasts"][0]["target"].isoformat() == "2025-12-26"
    for old, new in zip(a["forecasts"], b["forecasts"], strict=True):
        assert old["backtest"] == new["backtest"]
        assert 0 < old["positive_probability"] < 1
        assert -1 <= old["lower"] <= old["upper"]
        assert 0 <= old["backtest"]["brier"] <= 1


def test_gap_and_stale_guard():
    s = snapshot()
    assert forecast.report(replace(s, rows=s.rows[:-1]))["status"] == "stale"
    assert (
        forecast.report(replace(s, rows=s.rows[:100] + s.rows[-300:]))["available"]
        == 300
    )


def test_owner_and_public_get_filings_but_separate_forecasts(monkeypatch):
    s = snapshot()
    client = TestClient(api.app)
    monkeypatch.setattr(public_data, "stock_page", lambda symbol: HEADER + form())
    monkeypatch.setattr(api.public_provider, "market", lambda symbol: s)
    monkeypatch.setattr(
        api.alpaca,
        "market",
        lambda symbol: replace(s, source="Alpaca SIP", return_basis="total"),
    )
    monkeypatch.setattr(
        disclosures,
        "report",
        lambda symbol: {"items": disclosures.parse(HEADER + form(), symbol, NOW)},
    )
    for owner in (True, False):
        monkeypatch.setattr(
            api.accounts, "use_alpaca", lambda request, owner=owner: owner
        )
        r = client.get("/api/forecast/MSFT")
        assert r.headers["Cache-Control"] == "private, no-store"
        assert r.json()["source"] == ("Alpaca SIP" if owner else "Finviz")
        assert "large_buys" in r.json()["features"]
        assert client.get("/api/disclosures/MSFT").json()["items"][0]["large_buy"]
