# Equity value and entry scenarios

StockLens estimates a value for one common share from the cash available to common shareholders. It keeps this calculation independent of the return model and price simulation. Changing the closing price changes the comparison only.

## Inputs

Start with **normalized annual free cash flow to common equity per share**, in USD, for the base year. Estimate sustainable cash after interest, taxes, reinvestment and net borrowing. For a conventional US business, a starting point is operating cash flow less capital expenditure, plus net debt issued, less preferred dividends where applicable. Check interest classification, one-off items, working capital swings, maintenance investment and dilution against the filings. Use the same split-adjusted share basis as the last raw close. Model future issuance or repurchases consistently in per-share growth.

Use the latest information publicly available **by the price date**. The calculator cannot verify when a filing was public. It uses the scenario inputs you choose. Supply the starting cash flow from verified filings. A firm with persistently negative cash flow or a business facing a major restructuring needs a different model.

All rates in the API are annual decimal fractions. Use numbers, including 0.10 for 10%. All assumptions must be consistent with nominal USD flows.

| Field | Meaning | Allowed range |
|---|---|---|
| fcfe_per_share | Base year normalized FCFE per share | $0.000001 to $100 million |
| growth | Annual FCFE per share growth during explicit forecast | −50% to 50% |
| cost_of_equity | Required return on common equity | 1% to 50% |
| terminal_growth | Sustainable perpetual growth after year N | −5% to 6% |
| years | Forecast length | 1 to 10, default 5 |
| margin_low, margin_high | Smaller and larger discounts to value | 0% ≤ low < high < 100%, defaults 15% and 30% |

The cost of equity must exceed terminal growth by at least one percentage point. These bounds are computational safeguards. A plausible long-run growth rate still depends on the business, reinvestment needs and economy.

## Verification example

A hypothetical $5 annual per-share flow with zero growth forever at a 10% required return has a value of $50. A $40 close gives 25% potential upside to this scenario and a 20% discount to value. These ratios have different denominators.

```python
from stocklens.valuation import Assumptions, calculate

case = Assumptions(
    fcfe_per_share=5,
    growth=0,
    cost_of_equity=0.10,
    terminal_growth=0,
)
result = calculate(case, last_close=40)
print(round(result["fair_value"], 2))  # 50.0
print(round(result["entry_low"], 2), round(result["entry_high"], 2))  # 35.0 42.5
```

## Method and limitations

With base FCFE per share F, explicit growth g, cost of equity r, terminal growth h and forecast length N, cash flows arrive at each year end.

```text
PV explicit = sum(F × ((1 + g) / (1 + r))^t, t = 1..N)
PV terminal = F × ((1 + g) / (1 + r))^N × (1 + h) / (r − h)
fair value  = PV explicit + PV terminal
entry low   = fair value × (1 − margin_high)
entry high  = fair value × (1 − margin_low)
```

The first terminal cash flow is in year N + 1. FCFE already incorporates debt service, so deducting debt again would understate value. The terminal weight is the present value of all post-forecast flows divided by total equity value. A warning appears at 75% or higher. The 3 × 3 sensitivity grid varies cost of equity by row and terminal growth by column, each by −1, 0 or +1 percentage point. Invalid combinations return null.

The range reflects chosen valuation discounts. It has no calibrated probability of success. To evaluate an entry rule, archive timestamped forecasts and contemporaneous filings, fix the margin choices before testing and compare subsequent total returns with an independent benchmark, including fees, delisted shares and periods with no trades. An ML error score alone cannot validate this separate rule.

## Legacy statement parser (offline only)

The deployed service does not request Yahoo statements or suggest a starting cash flow. The following describes the offline parser tests. The parser uses the latest 12-month fiscal period no later than the quote date. All inputs must match on fiscal date and USD reporting currency. The proposal is withheld for an incomplete period, a period more than 548 days old, a stock split on or after that period end, nonpositive underlying free cash flow (including when borrowing makes FCFE positive), or a nonpositive or out-of-bounds estimate.

```text
Estimated FCFE/share =
    (free cash flow + net debt issuance + signed preferred dividend payments)
    / fiscal year-end ordinary shares
```

- Yahoo free cash flow is checked against operating cash flow plus signed capital expenditure when both are available, with a tolerance of 0.1% or $1, whichever is larger. Those two components can supply a missing free cash flow figure.
- The aggregate net debt issuance field is required. Gross issuance and repayment lines can omit short-term financing. A reported zero is valid. Missing amounts cannot be treated as zero.
- Unreported preferred payments are excluded and flagged. Check the issuer's filings before using the resulting amount. The denominator is historical ordinary shares outstanding and may differ from diluted shares, current shares, or the ratio for a depositary receipt.
- One fiscal year may include unusually high borrowing, asset purchases, reinvestment or working capital movements. Verify sustainable cash generation and consider entering a normalized amount manually.

Yahoo fiscal dates identify reporting periods. Publication dates and historical data vintages are unavailable, and statements may have been revised. Use this suggestion only for current scenario exploration. It does not enter training, return estimates or historical evaluation.
