# StockLens forecast protocol

`stocklens.model.evaluate(prices, days=days)` measures forecasting error for **one symbol at a time**. It predicts the next 21 observed rows' simple adjusted return, `adjusted[t+21] / adjusted[t] - 1`. A result of 0.03 means 3%. These forecasts are experimental. Price targets, fair-value assumptions and investor preferences never enter the training set.

## Reading a report

- `model` identifies the candidate with the lowest validation mean absolute error (MAE). **Zero return** is a real option. Selecting it means the learned candidates failed to improve validation MAE.
- `estimated_return` uses the selected candidate refitted through the last mature outcome strictly before the current origin.
- `candidates` lists pooled walk-forward validation MAE alongside final test MAE and root mean square error (RMSE). Lower is better. Check `test_windows` and compare `mae` with `zero_return_mae`. A validation winner can lose to the benchmark on the test.
- `backtest` pairs forecasts with subsequent observed returns in the final test. `regimes` breaks down those errors by whether the security's trailing 63-row return at forecast time was positive. There is no look-ahead classification of bear or bull markets.
- `interval` gives an empirical range around the latest estimate. Check the realized test `coverage` before using it. A nominal level of 80% does not guarantee future coverage.

## What gets fitted

The current protocol is `walk-forward-v1`. It needs at least 504 positive, finite, ascending-in-time daily observations. A 64-price trailing window supplies 1-, 5-, 21- and 63-row momentum, population standard deviations of daily returns over 21 and 63 rows, and drawdown from the highest price in that window. Each feature uses only prices known through the origin's close.

| Candidate | Fixed configuration |
| --- | --- |
| Zero return | Predict a zero change on every date |
| Ridge | Training-only standardization and L2 penalty of 1, unpenalized intercept |
| Extra trees | 40 randomized trees, maximum depth 4, minimum 21 training rows per leaf |
| Gradient boosting | 32 depth-2 regression trees, learning rate 0.04, minimum 21 rows per leaf |

Both ensembles use seed 17. Predictions have a floor of −100%. No hyperparameters are chosen using the final test.

## Chronological evaluation

1. **Build the time grid.** The first forecast origin is row 210 (zero-based). Subsequent origins are 21 rows apart. Consecutive scored returns share an endpoint but no intervening returns. Only full targets are scored. Up to 20 recent rows can fall after the last completed test window.
2. **Reserve the final block.** Test origins start at the first grid point on or after `floor(0.8 × row count)`. All earlier scoring windows whose labels reach that origin are excluded from selection and calibration.
3. **Set aside calibration data if available.** When at least 19 pre-test scoring windows remain, reserve the last quarter rounded down, with a minimum of ten. Remove the selection window ending at the first calibration origin. Otherwise keep all eligible pre-test windows for selection and return a null interval.
4. **Walk forward.** Group selection origins into folds of up to six consecutive windows. Refit each candidate before each fold on all feature rows whose 21-row label ends **strictly before** the first forecast in that fold. This purges 21 potential training rows and leaves 126 mature labels for the first fit. Fit once per fold and update trailing features at each forecast origin. Choose the lowest pooled validation MAE, weighting each scored window equally. Zero wins a tie. `folds` contains dates, sample sizes and scores.
5. **Calibrate independently.** Fit the selected candidate before the calibration block using the same purge. Take absolute errors from these held-out windows, sort ascending and use the one-based rank `ceil(0.8 × (count + 1))` as the error radius. Keep the radius fixed through testing and the latest forecast.
6. **Audit the frozen choice.** Refit all candidates once on strictly mature pre-test observations, including available calibration history. Keep weights fixed through the final block. Score the preselected candidate and alternatives on identical origins. Only after scoring, refit the selected model separately for the latest estimate. This final refit never revises backtest predictions.

When supplied, dates must increase strictly and match the price count. Without dates, the report uses null date fields. For isolated experiments, `evaluate(prices, model_factory=Factory)` compares a custom estimator against zero. Provide a unique `name`, `fit(X, y)` returning the fitted object, and `predict(X)` returning one finite return per row. Keep preprocessing inside fit and predictions independent of neighboring test rows.

## Limits and reproducibility

Adjusted prices can be revised. This experiment assumes the imported history is valid and does not reconstruct historical releases or a point-in-time universe including delisted names. A row counts as a session only when the imported sample follows a complete trading calendar. Refits, overlapping training labels, regime shifts and dependent returns limit interval calibration. Synthetic runs validate software behavior only.

These are close-to-close prediction errors. They do not measure executable trading profits, account for slippage, or justify a buy signal. Preserve the data snapshot, as-of date and model version when comparing runs. Changing the snapshot can move the test boundary. Repeatedly tuning against an inspected test period invalidates its use as independent evidence.

Run `python -m pytest -q tests/test_model.py` to check purging, future-price perturbations, benchmark selection, chronological reporting and metric arithmetic.
