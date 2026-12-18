"""Optional live equity DCF inputs from Yahoo Finance's annual time series.

Fiscal dates do not establish what was public at an earlier point in time.
Never use these observations as historical features.
"""

from datetime import date
from math import isclose, isfinite

FIELDS = (
    "annualOrdinarySharesNumber",
    "annualOperatingCashFlow",
    "annualCapitalExpenditure",
    "annualFreeCashFlow",
    "annualNetIssuancePaymentsOfDebt",
    "annualPreferredStockDividendPaid",
)


def unavailable(reason: str, fiscal_end: date | None = None) -> dict:
    return {
        "status": "unavailable",
        "reason": reason,
        "fcfe_per_share": None,
        "fiscal_end": fiscal_end.isoformat() if fiscal_end else None,
        "inputs": {},
    }


def _annual_reports(payload: dict, as_of: date, expected_symbol: str | None) -> dict:
    series = payload["timeseries"]
    if series.get("error"):
        raise ValueError("Yahoo Finance returned a financial statement error.")
    reports = {}
    symbols = set()
    for result in series["result"] or []:
        symbols.update(result.get("meta", {}).get("symbol", []))
        for key in FIELDS:
            for row in result.get(key) or []:
                if not row or row.get("periodType") != "12M":
                    continue
                fiscal = date.fromisoformat(row["asOfDate"])
                if fiscal > as_of:
                    continue
                report = reports.setdefault(fiscal, {})
                if key in report and report[key] != row:
                    raise ValueError("Conflicting entries for the same fiscal period.")
                report[key] = row
    if len(symbols) > 1 or (expected_symbol and symbols != {expected_symbol}):
        raise ValueError("Conflicting tickers in annual statements.")
    return reports


def _components(report: dict) -> dict:
    values = {}
    for key, row in report.items():
        if row.get("currencyCode") != "USD":
            raise ValueError("Annual inputs must share one USD reporting basis.")
        raw = row["reportedValue"]["raw"]
        if type(raw) not in (int, float) or not isfinite(raw):
            raise ValueError("A reported annual amount is invalid.")
        values[key] = float(raw)

    shares = values.get("annualOrdinarySharesNumber")
    if not shares or shares < 0:
        raise ValueError("Missing or invalid fiscal year-end ordinary shares.")

    fcf = values.get("annualFreeCashFlow")
    operating = values.get("annualOperatingCashFlow")
    capex = values.get("annualCapitalExpenditure")
    if operating is not None and capex is not None:
        if capex > 0:
            raise ValueError("Unclear capital expenditure sign.")
        if fcf is None:
            fcf = operating + capex
        elif not isclose(fcf, operating + capex, rel_tol=0.001, abs_tol=1):
            raise ValueError(
                "Free cash flow does not reconcile with operating cash flow and capex."
            )
    if fcf is None:
        raise ValueError("Missing free cash flow for the latest annual period.")

    net = values.get("annualNetIssuancePaymentsOfDebt")
    if net is None:
        # Yahoo's gross issuance/repayment pair can omit short-term financing.
        raise ValueError(
            "Missing aggregate net borrowing for the latest annual period."
        )
    preferred = values.get("annualPreferredStockDividendPaid")
    if preferred is not None and preferred > 0:
        raise ValueError("Unclear preferred dividend payment sign.")
    return {
        "free_cash_flow": fcf,
        "net_borrowing": net,
        "shares": shares,
        "preferred_dividends": preferred,
    }


def parse(
    payload: dict,
    as_of: date,
    splits: list[tuple[date, float]],
    *,
    expected_symbol: str | None = None,
) -> dict:
    """Propose an unnormalized annual FCFE proxy only for the current snapshot."""
    fiscal = None
    try:
        reports = _annual_reports(payload, as_of, expected_symbol)
        if not reports:
            return unavailable("No recent annual statements are available.")
        fiscal = max(reports)
        if (as_of - fiscal).days > 548:
            return unavailable("Latest annual period is over 548 days old.", fiscal)
        if any(day >= fiscal for day, _ in splits):
            return unavailable(
                "A subsequent split makes the per-share basis uncertain.", fiscal
            )
        inputs = _components(reports[fiscal])
        if inputs["free_cash_flow"] <= 0:
            return unavailable(
                "Nonpositive free cash flow. Borrowing alone cannot support this automatic scenario.",
                fiscal,
            )
        total = inputs["free_cash_flow"] + inputs["net_borrowing"]
        if inputs["preferred_dividends"] is not None:
            total += inputs["preferred_dividends"]
        per_share = total / inputs["shares"]
        if not 1e-6 <= per_share <= 1e8:
            return unavailable(
                "Annual FCFE proxy is nonpositive or outside DCF limits.", fiscal
            )
    except ValueError as exc:
        return unavailable(str(exc), fiscal)
    except (KeyError, TypeError, AttributeError, OverflowError):
        return unavailable(
            "Annual statement data are incomplete or unreadable.", fiscal
        )
    reason = "One fiscal year only. Check net borrowing, dilution, and sustainable cash flow."
    if inputs["preferred_dividends"] is None:
        reason += " Preferred dividends unreported and excluded."
    return {
        "status": "ok",
        "reason": reason,
        "fcfe_per_share": per_share,
        "fiscal_end": fiscal.isoformat(),
        "inputs": inputs,
    }
