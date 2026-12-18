# Risk and wealth scenarios

Both calculations use **the most recent gap-free sequence of completed adjusted closes**, ending on its as-of date. They describe a single fully invested asset. Rates, drawdowns and probabilities are fractions. For example, 0.02 is 2%. Prices must be positive and finite and supplied in increasing session order.

These functions count consecutive observations as trading sessions. Check the data provider's calendar and corporate-action handling before interpreting the output. A missing observation merges multiple sessions into a single observed return. A split or dividend that the vendor missed can distort every downstream calculation. For a historical study, truncate the input to information available at the evaluation date.

## Historical risk

`stocklens.risk.analyze(prices, days, risk_free_rate=0.0)` uses daily simple returns. At least 253 closes provide 252 observations. For shorter histories the function still reports drawdowns but leaves return statistics null.

| Field | Definition |
| --- | --- |
| `annualized_volatility` | Sample standard deviation of daily returns using n − 1, times √252. |
| `sharpe` | Mean daily return less a constant daily risk-free rate, divided by the sample standard deviation, times √252. The default effective annual rate is zero. The daily equivalent of an annual rate r is (1 + r)^(1/252) − 1. A standard deviation at or below 1e-14 yields null. |
| `var_95` | Empirical one-session 95th percentile of loss, where loss equals minus the simple return. Uses the lowest loss value whose cumulative probability reaches 95%. |
| `expected_shortfall_95` | Average of exactly the largest 5% of the observed loss distribution. With 252 observations this includes the 12 largest losses and 60% of the 13th, divided by 12.6. |
| `current_drawdown` | Final adjusted close divided by the highest adjusted close to date, minus one. |
| `max_drawdown` | Most negative drawdown relative to a running high. Dates identify the last visit to that peak, the first deepest trough and the first recovery to at least that peak. Unrecovered dates are null. With no decline all three dates are null. |

Positive VaR and expected shortfall indicate losses. If every return is positive the metrics may be negative. The square-root-of-time annualization convention assumes negligible serial dependence. These are historical estimates. A small tail sample is especially sensitive to individual observations and cannot establish a ceiling on future losses.

## Monte Carlo

`stocklens.risk.simulate(prices, horizon=252)` generates 10,000 paths by resampling historical **blocks of 21 consecutive returns** with replacement. It uses a local NumPy random generator seeded with 42. A minimum of 253 closes applies. Horizons are integer counts from 1 through 2,520 sessions.

1. Start every path with USD 10,000.
2. Draw one independent, uniformly distributed valid start per path. Multiply current wealth by the block's final adjusted price divided by its opening adjusted price. This equals compounding all gross returns within that block.
3. Repeat until the horizon, shortening the final block as needed and sampling it from every valid start for that length.
4. Record cross-sectional wealth percentiles at day zero, each block boundary and the endpoint. The loss probability counts terminal balances strictly below USD 10,000.

The bands are **pointwise percentiles**. The fifth percentile line may follow different paths at different dates. The loss probability measures a loss at the horizon, even if the balance temporarily fell earlier. Wealth includes reinvestment only to the extent that the adjusted prices reflect dividends. The calculation excludes taxes, fees, inflation and cash flows.

This simulation preserves dependence within each block and breaks it at joins. Source blocks overlap, and observations near the beginning and end occur in fewer blocks. The simulation implicitly assumes the observed return distribution remains relevant. It cannot introduce crashes absent from the sample or account for a new regime. It is independent of the forecast and valuation models and supplies no price target or entry recommendation.
