# Model handoff

The first target is the next 21 observations' adjusted return, computed as adjusted[t+21] / adjusted[t] - 1. This is approximately one trading month for complete daily data. The model is for experiments only.

## Current contract

The API calls `stocklens.model.evaluate(prices)` with positive adjusted closes sorted oldest first. Supply a model factory to compare candidates. Each object must expose a versioned `name`, implement `fit(X, y)` returning itself, and return a one-dimensional array from `predict(X)`. Keep the UI response keys and fractional units stable.

The ridge baseline uses 5, 21 and 63 row momentum and 21 row daily return volatility. It requires 504 observations. The earliest 80% of eligible origins are candidates for training. Training labels overlapping the first test origin are discarded. Scaling is learned only from training rows. The last 20% are scored every 21 rows using mean absolute error against a zero-return forecast. A fresh fit on all completed labels supplies the latest estimate. Model fitting currently runs per request.

## Suggested next iteration for Ultra

1. Add a licensed historical provider behind the importer. Track exchange calendars, missing sessions, corporate actions, delistings and point-in-time data availability. Keep a separate timestamped quote endpoint for recent prices.
2. Implement expanding-window evaluation with a 21-row purge, training-only preprocessing and a final untouched test period. Compare ridge, zero return and a new candidate on identical folds. Test that changing future prices cannot alter earlier features or predictions.
3. Report errors by ticker and market regime, prediction interval coverage and sample size. Avoid tuning against the final test set. Synthetic results validate software only.
4. Move fitting to an offline job and version the feature definitions, training cutoff, data snapshot and metrics. Serve predictions from a cache keyed by model version, ticker and as-of date.
5. Keep fair-value scenarios separate from return estimates. Any entry range needs documented assumptions, uncertainty and an independent evaluation.
