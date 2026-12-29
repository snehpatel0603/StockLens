import json
from datetime import date

from stocklens import company

TODAY = date(2026, 12, 22)
PAGE = """quote:{td:"2026-12-21",h52:115,l52:80,uid:"BRK.B"},marketCap:10000,
marketCap:"1.03T",marketCapGrowth:-3.4,revenueGrowth:7.8,epsGrowth:9,
eps:"2.06",peRatio:"23.50",forwardPE:"22.04",dividend:"$1.90 (2.15%)",
earningsDate:"Jan 27, 2027",earningsDateLabel:"Est. Earnings",description:"Test" """.replace(
    "\n", ""
)


def test_snapshot_dates_class_and_units():
    f = company.summary(PAGE, "BRK-B", TODAY)
    assert f["as_of"] == date(2026, 12, 21)
    assert (f["low"], f["high"], f["pe"], f["forward"]) == (80, 115, 23.5, 22.04)
    assert f["yield"] == 2.15 and f["cap_growth"] == -3.4
    assert f["estimated"] and f["earnings_date"] == date(2027, 1, 27)
    assert company.summary(PAGE, "OTHER", TODAY) == {}
    assert company.summary(PAGE, "BRK-B", date(2027, 1, 1)) == {}
    assert company.summary(PAGE, "BRK-B", date(2026, 12, 1)) == {}


def test_earnings_deduplicate_and_exclude_unreported():
    rows = [
        {
            "dateTimestamp": t,
            "eventType": "chartEvent/earnings",
            "epsActual": v,
            "epsEstimate": -0.4,
        }
        for t, v in [
            (1793219400, -0.2),
            (1793219400, -0.2),
            (1800000000, 1),
            (1750000000, None),
        ]
    ]
    page = json.dumps({"ticker": "TEST", "chartEvents": rows}, separators=(",", ":"))
    assert company.finviz(page, "TEST", TODAY)[1] == [
        {"date": date(2026, 10, 28), "actual": -0.2, "estimate": -0.4}
    ]
    assert company.finviz(page, "OTHER", TODAY)[1] == []


def test_missing_fundamentals_not_zero(monkeypatch):
    monkeypatch.setattr(company.public_data, "stock_page", lambda symbol: "")
    monkeypatch.setattr(company, "fetch", lambda url: "bad data")
    f = company._facts("TEST", TODAY, 123)
    assert f["low"] is None and f["high"] is None and not f["quarters"]
    assert company.number("NaN") is None


def test_segment_checks_industry_ticker_and_peer_list():
    page = """"ticker":"TEST"
    <a href="/screener/stocks?v=111&f=industry_oil" title="Oil &amp; Gas">
    <a href="/screener?t=TEST,PEER,OTHER,PEER">Peers</a>
    <span data-boxover-ticker="OTHER" data-boxover-company="Other" data-boxover-industry="Banks">
    <span data-boxover-ticker="PEER" data-boxover-company="Peer Inc" data-boxover-industry="Oil &amp; Gas">
    <span data-boxover-ticker="INDEX" data-boxover-company="Index" data-boxover-industry="Oil &amp; Gas">"""
    assert company.segment(page, "TEST") == {
        "industry": "Oil & Gas",
        "peers": [{"symbol": "PEER", "name": "Peer Inc"}],
    }
    assert company.segment(page, "OTHER") == {}
    assert (
        company.segment(page.replace("Oil &amp; Gas", "Exchange Traded Fund"), "TEST")
        == {}
    )
