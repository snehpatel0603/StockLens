# StockLens

StockLens is a one-page US stock research dashboard. Search a company or ticker to see a decision, a pullback range, a live or historical chart, valuation, earnings and annualized returns. The verified owner's price feed uses Alpaca and public sessions use the configured public providers.

## Run

Use Python 3.12 and an internet connection. In the project directory run these commands on macOS or Linux.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn stocklens.api:app --host 127.0.0.1 --port 8866
```

On Windows PowerShell, replace the first two lines with `py -3.12 -m venv .venv` and `.venv\Scripts\Activate.ps1`.

Open [StockLens](http://127.0.0.1:8866/) and enter a ticker such as AAPL. Try a new search or open a symbol directly, for example [MSFT](http://127.0.0.1:8866/?symbol=MSFT). Select the correct listing when names are ambiguous. Use the Analyze button to refresh. The quote is a timestamped regular-market observation that can be delayed. No automatic streaming feed is required.

## Optional Groq outlook

Set `GROQ_API_KEY` on the server only. After loading a stock, the dashboard requests `POST /api/context/{symbol}`. The server sends the ticker and selected public financial ratios, earnings results, company and market headlines and a Form 4 summary to Groq. No account data, Alpaca content, private prices, URLs, client prompts or watchlists are included. See Groq's terms and your provider data rights before enabling this feature. Remove the key to disable it.

Groq selects evidence for each point and assesses news sentiment. StockLens displays the cited evidence directly. The public outlook is shared per ticker in memory for up to an hour. A new company headline or filing can prompt a refresh after ten minutes. Up to four calls per minute and thirty per rolling day are allowed per process. These counters reset on restart. They do not enforce a billing limit. Provider limits can be lower. Failures fall back to StockLens and optional on-device explanations. GPT-OSS 120B is requested first on Groq. A model retirement, missing model or unusable output can trigger Llama 3.3 70B. Failed requests are cached for one minute and provider cooldowns still apply.

Expand **Compare the AI experiment with StockLens** to inspect the first paired forecasts and their realized errors. The original forecasts and entry range stay fixed. A [learned downside warning](MODEL.md#learning-from-completed-forecasts) can pause a Buy. See [the experiment protocol](MODEL.md#groq-paired-experiment).

## Research brief

Look below the assessment for **Research brief**. The default summary combines company checks, financial headline classification, ranked reporting, earnings dates, disclosures and backtest context when available. Select a numbered citation to jump to the evidence.

On a compatible device and secure origin, choose **Explain with AI** to generate a plain-English explanation using the browser's built-in [Prompt API](https://developer.chrome.com/docs/ai/prompt-api). The browser may first offer **Download & explain** for a model of several GB. Availability depends on browser version, hardware, free storage and local policy. StockLens never starts the model download automatically. This integration needs no AI provider key, inference server or subscription. The browser receives only the selected research evidence for generation. This on-device feature sends no prompts to an external AI service and does not save generated text to the prediction ledger.

The standard summary remains available if the browser has no compatible model, generation fails, or output validation fails. Citations identify inputs, not proof of correctness. The explanation cannot change a decision, price, buying range, forecast or score. Run `node tests/brief.mjs` and `node tests/decision.mjs` with Node 24 for the JS tests. The model interface is simulated in automated tests.

## Forecasts and insider activity

After a search, open **Return forecast** below the price chart. The 7-, 30- and 90-day estimates use the latest completed close. Expand the comparison to see whether the ensemble beat a flat forecast and how much history is available. The experiment does not change the Buy, Wait or No Buy screen. See [the protocol and limitations](MODEL.md#calendar-forecasts-on-the-dashboard).

**News & sentiment** includes recent purchases and sales listed on Finviz with links to SEC Form 4 filings. A large purchase means at least $1 million in one reported transaction. This covers reporting insiders and certain beneficial owners. Anonymous trades and unreported purchases cannot be identified. Public and owner sessions see the same disclosure feed. The verified owner keeps Alpaca for the price series.

The Docker image includes the OpenMP runtime. On a minimal Linux host install libgomp1 if absent. On macOS LightGBM may require libomp. The CPU models use no paid inference API.

## Forecast track record

StockLens records the first calendar forecast requested per symbol, provider, return basis, model version, anchor close and horizon. Repeating a search cannot revise that record. The dashboard shows the past year for the current series. No email, session token, watchlist or account ID is stored. Reports use the same verified owner check as the price feed. Public and personal series remain separate.

The first outcomes appear after the target closes. While pending, a forecast contributes no wins, losses or errors. Returns use the same adjustment vintage at both endpoints. A missing date or provider leaves the outcome pending. Direction compares a gain probability above 50% with a positive realized return. The decision check uses the base close and available fundamentals and news at issuance, which may differ from an intraday decision. A move above 2% counts for Buy, below −2% for No Buy, and between those boundaries for Wait. These descriptive thresholds pool different horizons. SPY is an ETF proxy for the S&P 500. Stock returns minus SPY returns use matched dates only, including reinvestment of reported SPY distributions for total-return series. Prices can move between the anchor close and issuance. This is a forecast comparison, not a trading simulation.

### Optional tracker deployment

Apply the forecast tracker migration in Supabase. Provision the SHA-256 digest of a dedicated random 32-byte hex token into the private writer table via an administrator connection, hashing the UTF-8 token string. Supply the token only as the server environment variable `STOCKLENS_TRACKER_KEY` alongside the existing Supabase URL and publishable key. Never use a service role key. Without the tracker configuration, standalone forecasts still work. Keep the writer table and ledger outside exposed schemas.

### Automatic forecasts after the close

Apply the [daily queue migration](supabase/migrations/20261229182119_daily_forecasting.sql) after the tracker. The [GitHub Actions workflow](.github/workflows/score.yml) runs at 22:17 and 23:47 UTC Monday through Friday. It uses short-lived GitHub OIDC tokens scoped to this repository's main-branch workflow. Database and market credentials stay on Render. Forks must update both workflow and server identity checks.

* The server checks the NYSE calendar and waits 45 minutes beyond the scheduled close. Only a fresh history ending on that session qualifies. No holiday runs or retroactive predictions. Each invocation processes one queue item and returns status only.
* The first pass freezes 50 [core tickers](stocklens/daily.py) on the private feed when configured, otherwise public. Add up to ten distinct recent forecast searches per feed from the past 14 days. Deduplicate within each feed. Private results remain private. Automated forecasts do not keep themselves on the recent list. Up to four recent names per feed may request an AI comparison within existing limits. Missing AI never blocks the original forecast.
* The second pass retries incomplete items after a 35-minute lease. A failed price feed or insufficient history can leave gaps. Original forecasts are immutable. Review saved and incomplete counts in Actions. The queue keeps 30 days of operational history.
* Each workflow also checks up to twenty batches of 30 due outcomes. Website visits retain the throttled fallback scoring path. Outstanding data can be retried after four hours. The scorecard uses one year of history. Monitor database storage, API limits and runner usage as coverage grows.

The **Experiments** disclosure below the main research contains forecasts, AI outlook, comparison, research brief and track record. It starts collapsed. Opening it does not create more requests.

## Watchlist highlights

Signed-in accounts with saved symbols see a summary on the overview page. The newest available session is labeled in Eastern time. The breadth bar counts stocks with known session changes. Stale histories, retry snapshots and older sessions are excluded. The largest moves appear first, with declines of 3% or more marked separately. A second list measures falls of at least 20% from a recent 52-week high. The watchlist has no cost basis, so neither is an account return.

The optional quote parameter `screen=true` includes the last 200 dashboard closes and session quality for the existing assessment. Only financial Buy candidates request headline checks. Limited news is labeled. Opening a report runs the full forecast and any learned adjustments, so its verdict can differ. Overview updates reuse watchlist quote refreshes and owner IEX ticks. The overview itself never starts ML training, forecast tracking or Groq requests.

## Decision dashboard

**Company quality** summarizes profitability, year-over-year revenue and EPS growth, and the last four earnings surprises. Strong means positive EPS, growing revenue and EPS, at least two beats and at most one miss. Weak means nonpositive EPS, both growth rates negative or three or more misses. Other complete cases are mixed. Missing or stale inputs show limited data. **Entry today** follows the existing verdict and describes the latest available price relative to the buying range when waiting.

For an active ticker only, StockLens checks up to three Finviz peers in the exact same industry. It requires recent, complete fundamentals from the same provider dated at most three days apart. A candidate must have strong quality, meet the Buy screen’s P/E limits and win on at least two metrics. Each growth advantage must reach one percentage point and a forward P/E advantage must be at least 5%. More wins rank first, then lower forward P/E. The optional link opens a separate assessment. Expand the decision details to check the third metric and the source. The comparison does not evaluate entry timing or change the underlying verdict.

The dashboard loads daily history and owner-only IEX minute bars through `/api/dashboard/{symbol}`. It adds the most recent intraday trade to the chart and updates the active minute as trades arrive. The quote and watchlist use the same feed. Prices can differ from other exchanges. The price graph, the annualized return series and the daily trend inputs retain their labeled adjustment basis. Live trades never enter model training.

The separate `/api/facts/{symbol}` request reads [Stock Analysis](https://stockanalysis.com/) for company metrics and the published 52-week trading range, [Finviz](https://finviz.com/) for quarterly EPS and fallback metrics, and [Nasdaq](https://www.nasdaq.com/) for fallback EPS. Results are cached in memory for up to 30 minutes. Source pages may change or block requests. Snapshot ratios and dividends are not recalculated on every tick. Providers may differ on forward periods and adjusted earnings. Check provider terms before redistributing data. Missing figures remain blank. A last report date is labeled separately from a future date.

- **Buy** requires at least 200 consecutive sessions, a price and 50-day average above the 200-day average, growing revenue and EPS, positive P/E ratios with forward P/E at most 30 and at most 110% of trailing P/E, and four recent comparisons with at least two beats and no more than one miss. Price must lie inside the buying range and more than 2% away from either annual extreme. A known upcoming report within seven days pauses a Buy.
- **No Buy** flags a failed trend, nonpositive trailing EPS, falling sales and EPS together, or at least three recent misses. The red range is a price reference only.
- **Wait** covers mixed signals and insufficient evidence for Buy. Stale daily history overrides all verdicts. Dividend yield and market capitalization give context. A high yield is not automatically good and a company can grow profits while its market value falls.

The range divides and multiplies the mean of 20 closes by one plus half the sample standard deviation of 20 daily returns. It requires 21 consecutive observations. This is a rule of thumb, not an estimate of intrinsic value. These thresholds have not been validated as a trading strategy. Run `node tests/decision.mjs` on Node 24 for the screen checks.

## Advanced research API

The original `/api/research/{symbol}` endpoint remains available for the following analyses. The dashboard skips training and simulations to reduce latency.

| Section | What to inspect |
| --- | --- |
| Overview | Last quote and completed close, price history, annualized 1–10 year adjusted returns, missing dates and drawdown |
| [ML & backtest](MODEL.md) | Expanding folds, ridge and tree ensembles, error vs. zero return, empirical uncertainty, frozen test and hypothetical performance after costs |
| [Valuation](docs/VALUATION.md) | Per-share equity cash flow, sensitivity grid and potential entry prices at editable discounts |
| [Risk lab](docs/RISK.md) | Volatility, Sharpe ratio, drawdown, daily value at risk and expected shortfall, plus 10,000 simulated wealth paths |

### Closing entry screen

The advanced API returns a technical buy candidate only when the last completed close and the 50-session average both exceed the 200-session average, and the close lies within the pullback zone. Divide and multiply the 20-session average by 1 + half the sample standard deviation of the last 20 daily returns. Clip the lower limit to the 200-session average. Only prices strictly above that trend qualify. A broken trend, stale data or fewer than 200 consecutive sessions cannot generate a buy. Levels use the analysis series rebased to the closing price. This screen does not use intraday quotes or the editable DCF range.

The historical replay enters at the next close, holds for 21 sessions, skips overlapping positions and deducts 0.10% per side. The sample is descriptive and has no independent validation as a strategy. ML forecasts are separate. See [the forecast protocol](MODEL.md) for the five-session and 21-session comparisons. The [Claude trading skills](https://github.com/tradermonty/claude-trading-skills) informed the review of trend and backtest practices. No third-party skill executes in the app.

### Reading the results

- The closing price chart measures price change. Annualized returns follow the displayed provider's dividend treatment. Each starting observation must fall on or within seven days before its anniversary. Compounding uses actual elapsed days divided by 365.2425. Missing tenors stay blank.
- The model predicts a 21-session return using the report’s stated dividend treatment. Model selection, error calibration and final testing use separate time periods. A zero-return forecast can win validation. Compare the selected model with zero on the final test even when the chart shows a large forecast.
- The trading simulation executes at the next close after a signal and charges 0.10% per change of position. Delayed execution shifts its return window by one session. It compares with buy and hold on matched dates.
- The starting DCF scenario assumes 5% annual cash flow growth for five years, a 10% cost of equity and 2% terminal growth. Entry prices apply 15–30% discounts. These are editable examples. Supply your own verified starting cash flow. Verify its sustainability and per-share basis. Growth, discount rates and margins are assumptions. The signal backtest does not validate these prices.
- The risk lab starts with $10,000 and samples blocks of historical returns. Its loss frequency describes the simulated paths. It cannot assign a reliable probability to future losses.

## Automatic failover

Public research uses Nasdaq and Finviz without a key. StockLens first tries [Tiingo](https://www.tiingo.com/account/api/token) then [EODHD](https://eodhd.com/register) when configured. Add either or both as **server environment variables** (Render → Environment), then restart the service.

| Variable | Purpose |
| --- | --- |
| `TIINGO_API_KEY` | Tiingo US daily prices and search |
| `EODHD_API_TOKEN` | EODHD US daily prices and search |

No .env file is loaded automatically. Keep keys out of Git and the browser. History coverage, quotas and redistribution rights depend on your plan. AAPL, AMZN and TSLA can use [EODHD’s public demo token](https://eodhd.com/financial-apis/api-for-historical-data-and-volumes/). If no configured provider delivers usable data, StockLens searches the [SEC listing directory](https://www.sec.gov/files/company_tickers_exchange.json) and fetches [Nasdaq](https://www.nasdaq.com/market-activity/stocks) daily stock history without a key. If the SEC directory is unavailable, StockLens checks [Nasdaq Trader](https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt) for equity listings. The directory is cached in memory for six hours. Ticker requests can still work when the directory is offline. These endpoints can also change, throttle or be unavailable from some hosting networks.

Nasdaq history can lag by a session and is limited to about ten years. The app displays the actual closing date, warns about missing sessions and rejects data more than three sessions behind. Nasdaq reports use split-adjusted **price returns** throughout, excluding dividends from annualized returns, forecasts, backtests, simulations and risk. The API identifies this with `return_basis: "price"`. Tiingo and EODHD use dividend-adjusted returns (`"total"`).

When a hosting network receives a 403 for a keyless feed, StockLens pauses that source for 15 minutes. Company search and history use separate sources, so a successful search does not guarantee that a report is available. For broader coverage during hosted outages, configure a server-side Tiingo or EODHD credential with suitable data rights. Check service logs for the provider name and HTTP status. Verify the deployed service tracks the release branch and test `/api/research/MSFT` after deployment.

Enter uppercase tickers directly to skip name search. Signed-in watchlists request prices automatically. Search does not fetch prices as you type.

Public reports use one end-of-day feed for the entire period. For Tiingo and EODHD the chart rebases adjusted prices to the final close to avoid plotting raw splits. Automatic DCF is disabled on backup data without verified split information. Manual scenarios remain available. Caches and cooldowns are per process.

## Data flow

```mermaid
flowchart LR
    Browser --> API[FastAPI]
    API --> Search[Tiingo, EODHD, SEC or Nasdaq Trader]
    API --> Prices[Tiingo, EODHD, Nasdaq or Finviz]
    API --> Reports[Manual cash flow assumptions]
    Prices --> Check[US calendar and corporate action checks]
    Check --> Gap[Consecutive completed sessions]
    Check --> Returns[Calendar returns]
    Gap --> ML[Walk-forward model evaluation]
    Gap --> Risk[Risk and Monte Carlo]
    Reports --> DCF[Equity cash flow scenarios]
    Check --> DCF
```

- History providers supply up to about 11 years of daily prices for USD equities on supported US exchanges. An NYSE session calendar approximates US listings, including early closes. Partial sessions are excluded. Invalid price pairs invalidate a public series. Duplicate dates and off-calendar dates fail closed. Gaps trim model and risk inputs to the newest consecutive run. No prices are forward filled.
- A first-day listing can show a quote while awaiting its first close. Fewer than 253 consecutive closes suppress annualized risk statistics and simulation. Fewer than 504 suppress model fitting. A short post-IPO record never gets extended with another company's history.
- The public service makes no Yahoo Finance requests. The legacy adapter remains for offline tests and shared data types. Public reports require manual DCF inputs. No current fundamentals enter past model features.
- Bounded in-process caches reuse successful searches for up to 30 minutes and charts for five minutes. A failed refresh can show a previously successful chart less than an hour old with its original timestamp and a warning. On fresh chart retrieval, any revised adjusted price or trading date invalidates the corresponding model fit. The report includes a SHA-256 fingerprint of its daily bars. Nothing needs seeding. Legacy CSV and fixture utilities are isolated from the API.
- Searches and symbols go to the providers listed above. Unofficial endpoints can change, rate-limit or refuse requests. Without a usable cached chart a price outage returns an explicit error. The application never silently substitutes sample prices. Check provider terms and data rights before use or redistribution. This build is intended for personal research. Public deployment needs a Python service and appropriate market-data rights.

## API and development

[Interactive API docs](http://127.0.0.1:8866/docs) are available while the server runs. All API rates and returns are fractions, prices are USD and timestamps use UTC. The browser converts quote times to Eastern time.

| Request | Purpose |
| --- | --- |
| `GET /api/forecast/MSFT` | Calendar return estimates, historical errors, positive-return probabilities and benchmark results |
| `GET /api/disclosures/MSFT` | Recent qualifying public Form 4 rows with SEC links |
| `GET /api/search?q=Microsoft` | Find US equity candidates |
| `GET /api/quote/MSFT` | Retrieve the last regular quote and completed daily close without model fitting |
| `GET /api/research/MSFT?horizon=252&risk_free_rate=0.04` | Compute the report. Horizon is 1–2,520 trading sessions, risk-free rate is effective annual and affects Sharpe only |
| `POST /api/valuation/MSFT` | Recalculate under user assumptions. Optionally pass the report's `as_of` date as a query parameter to reject a changed closing date |

Example scenario body with illustrative cash flow per share:

```json
{"fcfe_per_share":5,"growth":0.05,"cost_of_equity":0.10,"terminal_growth":0.02,"years":5,"margin_low":0.15,"margin_high":0.30}
```

### Verify offline

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Tests use generated inputs and mocked provider responses. They cover price revisions, look-ahead checks, calendar gaps, first-day listings, valuation arithmetic, delayed trading, fees and deterministic risk calculations. Live provider calls are kept out of CI.

Research results are historical and assumption-dependent. Adjusted prices and financial statements can be revised. The provider does not supply point-in-time vintages here. A single-symbol study does not represent a survivorship-bias-free investment universe.

## Personal Alpaca access

On the main site the verified owner can sign in normally. Set `STOCKLENS_ALPACA_USER_ID` to the owner UUID from Supabase Auth alongside the two server-side Alpaca keys below. The server verifies the session with Supabase and requires a confirmed email and an exact user ID match. Other accounts use public feeds. The optional Docker Compose settings use the same names in a private local `.env`.

The watchlist refreshes daily reference data on load, edits, manual refresh and every five minutes while visible. During regular US trading hours the owner dashboard also polls Alpaca IEX every five seconds for the selected report and saved stocks in batches of up to 50. These are timestamped last trades, not a tick-by-tick stream. Hidden tabs pause polling. IEX covers one exchange and can lag. If there is no eligible trade the table shows the dated daily close. Change compares a newer trade with the previous close, or two consecutive daily observations using the report return basis. Price moves around splits may distort intraday comparisons. Analysis always uses completed bars.


The owner-only view at `/personal/` uses Alpaca for completed daily bars, with a separate cache and protected API. The public site keeps its existing feeds. [Alpaca prohibits redistributing its API data](https://alpaca.markets/support/redistribute-alpaca-api). Keep the personal view private. Use HTTPS and a private browser window on shared computers. Close all private windows when finished because browsers can remember Basic authentication.

Set these secrets on the server under Render → Environment, then save and deploy.

- `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` from the paper trading dashboard
- `STOCKLENS_PASSWORD` with a separate randomly generated ASCII password of at least 20 characters

Sign in as `owner` using only the StockLens password. Never enter an API key into the browser login prompt. On startup a background check requests MSFT history and logs success or a sanitized error. Keys go only to the Alpaca data host. No balance, positions or trading endpoints are used.

The adapter requests consolidated SIP daily history with a 20-minute buffer after market close. If denied, it tries the IEX feed and labels the result. IEX covers one venue and can differ from the consolidated close. Adjusted bars supply returns and a matching unadjusted daily bar supplies the last dollar close. History starts no earlier than 2016. Automatic cash-flow valuation remains unavailable on these price-only inputs. Manual scenarios still work.

## Shared accounts and watchlists

Run the same FastAPI application on Render and on a PC. Both installations use one Supabase project for identities and saved tickers. Sign in separately on each host. PostgreSQL row-level security isolates users. Research availability depends on market providers. Saving a ticker never downloads a report or grants access to the owner's Alpaca feed.

1. For a new Supabase project, apply [the watchlist migration](supabase/migrations/202612210001_watchlist.sql) once. Skip this step when using an already configured project. Keep email confirmation enabled. Under Authentication → URL Configuration, set Site URL to your deployed HTTPS origin. Users confirm their email and then sign in on either host.
2. Set `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` in Render Environment. Only modern `sb_publishable_` keys are accepted. No database password or service-role key is needed. Without configuration, accounts remain hidden and research stays available.
3. Supabase's [default email service](https://supabase.com/docs/guides/auth/auth-smtp) is for team testing with low quotas. Configure custom SMTP before opening signup beyond team members, then set `STOCKLENS_PUBLIC_SIGNUP=1` to remove the team-only notice. This flag controls the notice, not access. Test email delivery and rate limits before inviting users.

Sign in uses only the password grant. Unknown emails and wrong passwords return the same error to protect account privacy. Only Create account requests a new signup confirmation.

Sessions use a Secure HttpOnly host-only cookie valid for up to one hour. Sign in again after expiry. Signing out clears the local cookie and requests revocation of that Supabase session. Existing access tokens can remain valid until expiry. The app never retains refresh tokens. Use a trusted HTTPS host or localhost. Never submit account passwords over HTTP on your LAN.

### Windows 11 sandbox

Install Docker Desktop with Linux containers and WSL2. Place the same Supabase URL and publishable key in an untracked `.env` in the repo root. Run from PowerShell in that directory.

```powershell
docker compose up --build -d
docker compose ps
```

Open http://localhost:8866/ in a current browser. The container listens only on the PC's loopback interface, runs as an unprivileged user with a read-only root filesystem and no host folders, and is limited to 2 CPUs and 2 GiB of RAM. It needs outbound Internet access. It receives no personal Alpaca credentials by default. Database policies protect the hosted data even if a client has the publishable key. This setup shares real accounts and watchlists, so use a separate staging project for destructive experiments. Docker is not a complete security boundary. For public hosting, use a dedicated VM and an authenticated HTTPS ingress with rate limits.

Stop with `docker compose down`. Stopping the PC does not delete hosted watchlists. Hosted free plans may pause for inactivity and data backups are a separate operational responsibility.

## Guest research and personal news

Signed-out visitors can search US stocks and read the dashboard without a watchlist. When the other history feeds fail, StockLens reads the daily chart from the same Finviz page used for earnings. This fallback typically covers about two years. It labels delayed quotes separately, waits 20 minutes after the scheduled close before including a daily bar, and reports price returns excluding dividends. Missing years remain unavailable. Review provider display and redistribution terms before public distribution.

The public dashboard checks Nasdaq RSS for ticker and SPY headlines every ten minutes while visible. If RSS fails, Finviz supplies related news. Only headlines naming the ticker, company or S&P 500 in the market sample can affect the screen. The classifier runs on the server and never supplies prices. Guest news has its own cache and does not use private credentials. Public research routes share a 120-request per minute budget per client address per worker.

Sign in with the configured Alpaca owner account and open a stock. The news panel shows timestamped company headlines and a market sample tagged SPY or QQQ. It refreshes every two minutes while the page is visible. It uses the [Alpaca News REST feed](https://docs.alpaca.markets/docs/historical-news-data) and a [compact financial sentiment classifier](MODEL.md#headline-classification) running in the existing Python service. There is no extra API key, background worker, home computer or paid inference dependency.

The dashboard waits for the first news check before displaying Buy. If coverage fails, it labels coverage as incomplete and can still use the available group. If both fail, it shows the financial decision alone. News cannot create a Buy or override No Buy. Access requires news entitlement on the configured Alpaca account. Only the owner can retrieve Alpaca news. Alpaca headline results are cached in process for up to two minutes. Free hosting may sleep and provider coverage can be delayed.

## Market strip

The public header shows the S&P 500, Dow 30, Nasdaq Composite, S&P/TSX Composite and CAD/USD. The cards link to Investing.com and use its intraday chart data, which can be indicative or delayed. Timestamps show the latest bar in Eastern time. Index charts use five-minute bars and CAD/USD uses 15-minute bars. The dashed line marks the last bar of the previous session. FX uses a 5 p.m. Eastern rollover. If the previous session is absent, change is unavailable.

The visible page refreshes every three minutes. The server shares cached results across users and marks older quotes on feed failure. US and Canadian countdowns use the NYSE and Toronto exchange calendars for scheduled regular sessions including holidays and early closes. Unexpected trading halts are outside this calendar. These cards are independent of personal Alpaca quotes and investment decisions.

If Investing.com is unavailable, TradingView supplies the latest level, daily change and timestamped opening levels from several intraday intervals. These mini charts can be sparse. They accumulate observed quotes in memory during the same trading session. Each card uses one source and links to its provider.
