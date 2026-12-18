from datetime import date

import pytest

from stocklens.fundamentals import FIELDS, parse

TODAY = date(2026, 3, 1)
ANNUAL = "2025-12-31"
BASE = {
    "annualOrdinarySharesNumber": 20,
    "annualFreeCashFlow": 100,
    "annualOperatingCashFlow": 140,
    "annualCapitalExpenditure": -40,
    "annualNetIssuancePaymentsOfDebt": -20,
}


def data(fields=BASE, *, fiscal=ANNUAL):
    return {
        "timeseries": {
            "result": [
                {
                    "meta": {"symbol": ["TEST"]},
                    key: [
                        {
                            "asOfDate": fiscal,
                            "periodType": "12M",
                            "currencyCode": "USD",
                            "reportedValue": {"raw": value},
                        }
                    ],
                }
                for key, value in fields.items()
            ]
        }
    }


def test_prefer_aggregate_debt_and_include_signed_preferred_dividends():
    assert "annualNetIssuancePaymentsOfDebt" in FIELDS
    payload = data(
        BASE
        | {
            "annualIssuanceOfDebt": 10,
            "annualRepaymentOfDebt": -10,
            "annualPreferredStockDividendPaid": -5,
        }
    )
    proposal = parse(payload, TODAY, [(date(2023, 1, 1), 5)])
    assert proposal["status"] == "ok"
    assert proposal["fcfe_per_share"] == pytest.approx(3.75)
    assert proposal["inputs"]["preferred_dividends"] == -5
    assert proposal["inputs"]["net_borrowing"] == -20
    assert proposal["fiscal_end"] == ANNUAL


def test_no_assumption_of_zero_debt():
    fields = BASE | {"annualIssuanceOfDebt": 10, "annualRepaymentOfDebt": -10}
    del fields["annualNetIssuancePaymentsOfDebt"]
    assert parse(data(fields), TODAY, [])["fcfe_per_share"] is None


def test_missing_direct_free_cash_flow_and_reported_zero_net_borrowing():
    fields = BASE | {"annualNetIssuancePaymentsOfDebt": 0}
    del fields["annualFreeCashFlow"]
    proposal = parse(data(fields), TODAY, [])
    assert proposal["fcfe_per_share"] == 5
    assert proposal["inputs"]["preferred_dividends"] is None
    assert "Preferred dividends unreported" in proposal["reason"]


def test_ignore_newer_periods_but_do_not_mix_incomplete_ones():
    payload = data()
    payload["timeseries"]["result"].extend(
        data({"annualFreeCashFlow": 123}, fiscal="2026-12-31")["timeseries"]["result"]
    )
    assert parse(payload, TODAY, [])["fcfe_per_share"] == 4
    assert parse(payload, date(2027, 2, 1), [])["fcfe_per_share"] is None


def test_reject_split_since_statement_or_stale_period():
    assert parse(data(), TODAY, [(date(2026, 1, 2), 2)])["fcfe_per_share"] is None
    assert parse(data(fiscal="2023-12-31"), TODAY, [])["fcfe_per_share"] is None


@pytest.mark.parametrize(
    "metadata",
    [{"currencyCode": "CAD"}, {"periodType": "3M"}, {"asOfDate": "2024-12-31"}],
)
def test_no_mixed_basis(metadata):
    payload = data()
    payload["timeseries"]["result"][0]["annualOrdinarySharesNumber"][0].update(metadata)
    assert parse(payload, TODAY, [])["status"] == "unavailable"


@pytest.mark.parametrize(
    "invalid",
    [
        {"annualOperatingCashFlow": 20},
        {"annualOrdinarySharesNumber": 0},
        {"annualCapitalExpenditure": 10},
        {"annualNetIssuancePaymentsOfDebt": float("nan")},
        {"annualNetIssuancePaymentsOfDebt": -100},
        {"annualFreeCashFlow": False},
        {"annualFreeCashFlow": None},
        {"annualPreferredStockDividendPaid": 10},
    ],
)
def test_no_invalid_proposal(invalid):
    result = parse(data(BASE | invalid), TODAY, [])
    assert result["status"] == "unavailable"
    assert result["fcfe_per_share"] is None
    assert result["inputs"] == {}


@pytest.mark.parametrize(
    "payload",
    [{}, None, {"timeseries": {"result": None, "error": {"code": "No fundamentals"}}}],
)
def test_provider_error(payload):
    assert parse(payload, TODAY, [])["status"] == "unavailable"


def test_no_valuation_on_wrong_symbol_or_debt_funded_fcf():
    assert parse(data(), TODAY, [], expected_symbol="OTHER")["status"] == "unavailable"
    fields = BASE | {
        "annualOperatingCashFlow": 30,
        "annualFreeCashFlow": -10,
        "annualNetIssuancePaymentsOfDebt": 30,
    }
    assert parse(data(fields), TODAY, [])["status"] == "unavailable"
