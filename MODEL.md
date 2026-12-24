# StockLens forecast protocol

## Calendar forecasts on the dashboard

The separate `/api/forecast/{symbol}` experiment predicts the simple return to the first scheduled NYSE close on or after 7, 30 or 90 calendar days from the latest completed close. It takes the most recent uninterrupted run of 400–1,260 bars. Stale series and cached outage snapshots are withheld. Price-only feeds support a dollar estimate. Dividend-adjusted returns include distributions, so the UI displays returns only for those feeds. Intraday trades, current P/E snapshots, news sentiment and screening verdicts stay outside training.

An equal-weight ensemble fits 24 depth-two regression trees each in LightGBM and XGBoost, using learning rate 0.05, minimum leaf size or Hessian weight 24, seed 17 and one CPU thread. Models are fitted on demand. A lock serializes training, and a 24-entry memory cache keys results by symbol, price source, return basis, rows and supplemental features.

- The first seven inputs are the momentum, volatility and drawdown features described below. Finviz contributes same-day volume relative to the previous 20 sessions, trailing four-quarter reported earnings divided by that day's Finviz price, and year-over-year reported EPS change divided by the absolute prior EPS. A release becomes usable on the next trading day. Missing inputs remain missing.
- Finviz Form 4 rows add the logarithm of one plus reported dollar purchases and sales separately and a count of purchases of at least $1 million per transaction. The 90-day lookback uses the filing date, excluding the forecast day itself. A trade on Monday filed on Wednesday first enters Thursday's forecast if Thursday is open. Proposed sales and exercises are excluded. With no qualifying observations these fields are missing. Models learn any association. A sale does not automatically imply a negative return.
- Provider pages are snapshots. Earlier filings may be truncated, historical EPS and split adjustments may be revised, and transaction coverage is incomplete. Date filters prevent use of later releases, but these are not archived point-in-time data. Interpret the backtests as exploratory.

### Calendar backtest

Version `calendar-v2` shrinks the equal-weight tree estimate toward zero. The initial tree weight is 15%. With at least 30 earlier scored origins whose outcomes are fully known, compute the mean reduction in absolute error versus zero from the original ensemble. Divide by the standard deviation of that reduction scaled by the square root of the approximate holding period in sessions divided by the sample size. Add 0.15 times this ratio to the initial weight and clip to 5–75%. This is a conservative heuristic, not a significance test. The latest fit uses mature errors only. Compare current, original and no-change MAE over identical windows.

After the first 96 labels have matured, split the remaining eligible forecast dates into five consecutive blocks. Before each block train only on outcomes ending strictly before its first date. Freeze the models for that block. Refit for the latest close using only labels ending strictly before it. No tuning uses test results.

For each origin, add previously matured out-of-sample residuals to the point forecast. The middle 80% is a historical error range. Positive-return odds count the fraction above zero, adding a smoothing weight of 5/7 times the horizon to each side to reduce overconfidence from overlapping observations. The published odds retain one quarter of the smoothed deviation from 50% because earlier reliability was weak. This heuristic cannot guarantee calibrated probabilities. Scoring starts after 30 matured residuals and requires 10 scored observations. Report mean absolute return error against a zero-return baseline and the Brier score for positive returns. Observations overlap. A separate count greedily selects disjoint return periods and the UI flags fewer than ten. This comparison does not measure profitability.

### Historical comparison on December 23, 2026

On the initial twelve Finviz series (AAPL, AMD, COST, DIS, F, JNJ, JPM, KO, META, MSFT, NVDA, XOM), the revised estimate had lower mean absolute error than the original in 27 of 36 symbol and horizon pairs. It beat zero in 18. Eight additional companies (CAT, CVX, IBM, MCD, ORCL, PFE, V, WMT) were reserved for a separate return-error check. The revised estimate beat the original in 21 of 24 comparisons and zero in 9. The table averages each company's MAE equally across these eight. This comparison concerns point forecasts only. It does not validate directional odds or future performance.

| Horizon | Original MAE | Revised MAE | Flat MAE |
| --- | ---: | ---: | ---: |
| 7 days | 3.75% | 3.54% | 3.54% |
| 30 days | 8.54% | 7.63% | 7.51% |
| 90 days | 17.16% | 14.16% | 13.03% |

The additional companies share market dates with the initial sample. The results are historical, with few non-overlapping 90-day periods. Data vendors revise history, and the dashboard's rolling estimates will change. The separate track record starts at issuance without backfilled wins.

## Trading-session experiments on the research API

`stocklens.model.evaluate(prices, days=days)` measures forecasting error for **one symbol at a time**. It predicts the next 21 observed rows' simple adjusted return, `adjusted[t+21] / adjusted[t] - 1`. A result of 0.03 means 3%. These forecasts are experimental. Price targets, fair-value assumptions and investor preferences never enter the training set.

The API also returns a separate `weekly` experiment using `horizon=5`. Replace 21 by 5 for outcome length, purge, origin spacing and trade holding period, with first origin at row 194. The historical features are unchanged. Only ridge and zero compete on this denser grid to limit compute. A zero estimate means no supported directional forecast. Coverage and mean width must be compared at the same horizon.

## Reading a report

- `model` identifies the candidate with the lowest validation mean absolute error (MAE). **Zero return** is a real option. Selecting it means the learned candidates failed to improve validation MAE.
- `estimated_return` uses the selected candidate refitted through the last mature outcome strictly before the current origin.
- `candidates` lists pooled walk-forward validation MAE alongside final test MAE and root mean square error (RMSE). Lower is better. Check `test_windows` and compare `mae` with `zero_return_mae`. A validation winner can lose to the benchmark on the test.
- `backtest` pairs forecasts with subsequent observed returns in the final test. `regimes` breaks down those errors by whether the security's trailing 63-row return at forecast time was positive. There is no look-ahead classification of bear or bull markets.
- `interval` gives an empirical range around the latest estimate. Check the realized test `coverage` before using it. A nominal level of 80% does not guarantee future coverage.

## What gets fitted

The current protocol is `walk-forward-v3`. It needs at least 504 positive, finite, ascending-in-time daily observations. A 64-price trailing window supplies 1-, 5-, 21- and 63-row momentum, population standard deviations of daily returns over 21 and 63 rows, and drawdown from the highest price in that window. Each feature uses only prices known through the origin's close.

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
5. **Calibrate independently.** Fit the selected candidate before the calibration block using the same purge. Take absolute errors from these held-out windows, sort ascending and use the one-based rank `ceil(0.8 × (count + 1))` as the error radius. This is the fixed baseline. Before calibration, if at least 30 selection windows exist, also compare volatility scaling on selection errors only. The scale is the mean of the trailing 21- and 63-session daily volatilities with a 0.001 floor. For each selection error starting at index 13, exclude the adjacent prior origin and estimate the 80% radius from earlier absolute errors divided by their own scales, multiplying by the current scale. Choose scaling only for lower mean interval score (twice the radius plus ten times any absolute error in excess of the radius). Calibrate the chosen rule on the separate calibration block. Freeze its multiplier and update only the trailing scale at each origin. Width metrics describe the symmetric bands before the −100% display floor.
6. **Audit the frozen choice.** Refit all candidates once on strictly mature pre-test observations, including available calibration history. Keep weights fixed through the final block. Score the preselected candidate and alternatives on identical origins. Only after scoring, refit the selected model separately for the latest estimate. This final refit never revises backtest predictions.

When supplied, dates must increase strictly and match the price count. Without dates, the report uses null date fields. For isolated experiments, `evaluate(prices, model_factory=Factory)` compares a custom estimator against zero. Provide a unique `name`, `fit(X, y)` returning the fitted object, and `predict(X)` returning one finite return per row. Keep preprocessing inside fit and predictions independent of neighboring test rows.

## Long or cash simulation

The separate `strategy` result applies a fixed rule to the selected model's frozen test predictions. It never feeds back into model selection, calibration or valuation.

- A positive prediction at close `t` allocates 100% to the stock at close `t+1`. A zero or negative prediction holds cash at zero interest. Each allocation lasts through close `t+22`, so the forecast and investment windows differ by one row. Entries and exits use adjusted price ratios.
- Incomplete windows are skipped. The simulation returns null if none are complete. `start` and `end` mark the first execution and final liquidation. `exposure` is the fraction of complete windows invested.
- Deduct 10 basis points from wealth for each change of position. Buying or selling counts as one trade. Staying invested across a boundary is free. The portfolio starts and ends in cash, including the final sale if needed.
- `net_return` and `buy_hold_return` are cumulative simple returns after costs over the same period. Buy-and-hold pays both entry and exit costs. For example, a 10% gain on one round trip becomes `1.10 × 0.999² − 1`, about 9.78%.

These hypothetical returns assume exact closing fills and fractional shares. The fixed cost is illustrative. Taxes, market impact and variable spreads are omitted.

## Limits and reproducibility

Adjusted prices can be revised. This experiment assumes the imported history is valid and does not reconstruct historical releases or a point-in-time universe including delisted names. A row counts as a session only when the imported sample follows a complete trading calendar. Refits, overlapping training labels, regime shifts and dependent returns limit interval calibration. Synthetic runs validate software behavior only.

Forecast errors and simulated returns cannot establish executable profits or justify a buy signal. Preserve the data snapshot, as-of date and model version when comparing runs. Changing the snapshot can move the test boundary. Repeatedly tuning against an inspected test period invalidates its use as independent evidence.

Run `python -m pytest -q tests/test_model.py` to check purging, future-price perturbations, benchmark selection, chronological reporting and metric arithmetic.

## Headline classification

Both public and owner dashboards use a separate English-language sentiment classifier on the server. It labels headlines as bearish, bullish, neutral or unclear (a maximum model score below 0.75). It uses binary word and word-pair features, a minimum training frequency of five documents and multinomial logistic regression. Runtime inference reads rounded JSON coefficients without loading pickled models. No headlines or user records go to an external model provider.

To reproduce the weights, download `sent_train.csv` and `sent_valid.csv` from [zeroshot's Twitter Financial News Sentiment dataset](https://huggingface.co/datasets/zeroshot/twitter-financial-news-sentiment/tree/ccbe24de388e287beb92dd393a335c376b350ac3) (MIT per its dataset card). Run `python -m scripts.train_sentiment /path/to/csv-directory` from the project root with the pinned requirements. The script checks SHA-256, removes empty and duplicate feature sets within each split and excludes validation rows matching any training feature set. Raw datasets are not distributed with StockLens.

Training used 9,274 posts. Of 2,244 held-out posts, 506 were unclear. Bearish precision was 80.4% and recall was 41.6%. Bullish precision was 85.1% and recall was 49.9%. Accuracy counting abstentions as errors was 68.9%. The validation posts differ from live news. Similar stories can span splits and these metrics do not establish forecasting accuracy or investment performance.

The news screen is separate from the historical forecast protocol. It never adds today's news to historical training rows. A 24-hour sample of up to 50 articles per group is filtered by timestamp and ticker. Headlines with at least 75% token-set overlap are grouped by keeping the most recent. For tagged feeds, only stories tagged exclusively to the requested group count toward the decision. The Finviz fallback lacks exclusive tags, so it requires a headline mention of the ticker or company name (or the S&P 500 for SPY). Ambiguous names can cause false matches. Two or more bearish headlines exceeding the bullish count in either group move Buy to Wait. No other verdict or price level changes. This heuristic can count multiple reports of one event and has no performance backtest.

## Research brief

After the existing headline classifier and deduplication, up to 50 focused titles per feed enter a TF-IDF word and bigram representation. Greedy selection favors mean cosine similarity to the group and a previously unrepresented directional tone, and penalizes maximum similarity to a previously chosen title. A maximum of three company titles and one market title can enter the brief. Ranking never changes the news pause rule.

The default brief selects existing evidence using deterministic rules. Optional generation runs in a fresh browser Prompt API session with a bounded evidence list and a structured response schema. Only the symbol, screen label, evidence IDs, source labels and plain text enter the prompt. Links are resolved from the application evidence list. The parser checks citation bounds and rejects malformed replies, numeric claims and certain advice phrases. These checks cannot establish factual support or fully eliminate misleading output. The app displays text only, gives the model no tools and discards sessions on completion. Changed evidence or a new ticker invalidates the previous explanation. No generated text enters model training or the decision process.

## Groq paired experiment

Only a valid positive or negative label citing a public company headline can shift the experimental return. Groq selects source IDs for the driver, risk and watch items. StockLens displays the corresponding evidence text directly and rejects generated prose in these items. An absent or invalid directional citation becomes neutral. Citation IDs and output structure are validated, but the model can still misinterpret its evidence. Only the separate experimental arm receives the adjustment.

The 7-, 30- and 90-day shifts are respectively ±0.25, ±0.15 and ±0.05 percentage points of return and ±1, ±0.6 and ±0.2 percentage points of gain probability, clipped to valid bounds. These are fixed experimental assumptions, not calibrated effects. A neutral observation keeps the two predictions equal. Generated prose stays out of the ledger.

The ledger stores a new pair of versions per model, source and return basis. The control copies the numerical forecast at the same time as the experiment, even if the original dashboard forecast was recorded earlier. Only matched origin, target, horizon and closing price with issue times at most two minutes apart qualify. Both mean absolute errors use the same realized control return. Each first issue remains immutable. Coverage depends on Groq availability, so the sample can be selective. The experimental prediction never replaces the original.


## Learning from completed forecasts

The weekday scoring job settles available outcomes after the close. On each new lookup the server rebuilds two small calibration models from the past year of first issues for that ticker, feed, return basis and horizon. Repeat searches for one close cannot multiply its weight. No additional Groq calls, training service or account identifiers are needed. Groq weights do not change.

Only settled targets strictly before the current anchor qualify. Forecasts issued at or after 9:30 a.m. Eastern on the next weekday are excluded, even across holidays. This limits intraday hindsight but does not eliminate after-hours information. For AI, both issues must qualify, use the same model family and match as described above. Neutral pairs carry no information about news weight and are skipped.

For each horizon, reserve the latest 12 or more eligible origins spanning at least that horizon. Training requires at least 24 earlier origins spanning at least the horizon with targets strictly before validation begins. Overlap within each block, repeated testing and search selection can bias results. The minimum is a safeguard, not proof of predictive power.

* ML applies one quarter of the median realized minus estimated return, capped at ±0.5 percentage points. Gain odds use one quarter of the mean binary residual, capped at ±3 points.
* AI weights the fixed news adjustment by training mean absolute error reduction divided by mean absolute shift, clipped to [0,1]. The two adjustments are displayed separately and never added together.
* Both mean absolute return error and Brier score must improve by more than 0.000001 on validation, and absolute errors must fall on a majority of cases. The check repeats on each lookup. Failing it restores the baseline. The scorecard still measures original first issues, not the adjusted screen.

Only a seven-day adjustment lowering both the estimate below zero and the gain probability below 50% can pause Buy. AI additionally requires the latest tone to be negative and the dashboard anchor to match. Neither layer initiates a Buy, overrides No Buy or changes the price range. Long horizons and rarely searched stocks may never collect enough eligible outcomes.
