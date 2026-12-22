import { watchlist, startLive } from "./watchlist.js";
import {
  plot,
  metrics,
  table,
  pct,
  usd,
  sign,
  zone,
  teal,
  blue,
} from "./charts.js";

const $ = (id) => document.getElementById(id);
let current,
  request = 0,
  queryId = 0,
  scenarioId = 0;
const tabs = [...document.querySelectorAll("nav button")];
function tab(name) {
  for (const b of tabs) {
    $(b.dataset.page).hidden = b.dataset.page !== name;
    b.setAttribute("aria-pressed", b.dataset.page === name);
  }
}
tabs.forEach((b) => (b.onclick = () => tab(b.dataset.page)));

function status(text) {
  $("status").hidden = !text;
  $("status").textContent = text;
}
// Confirmation links can carry tokens. Require normal sign-in and discard the fragment.
if (new URLSearchParams(location.hash.slice(1)).has("access_token"))
  history.replaceState(null, "", location.pathname + location.search);
const personal = location.pathname === "/personal/";
if (personal) {
  document.querySelector(".brand").href = "/personal/";
  document.querySelector(".api").textContent = "Public view";
  document.querySelector(".api").href = "/";
  startLive(api);
  $("provider").textContent = "Alpaca · Personal";
  $("provider").href = "https://alpaca.markets/data";
}
async function api(path, opts = {}) {
  const response = await fetch(
    (personal ? "/personal/api/" : "/api/") + path,
    opts,
  );
  if (!response.headers.get("content-type")?.includes("application/json"))
    throw Error("Service unavailable. Retry later.");
  const data = await response.json();
  if (!response.ok)
    throw Object.assign(Error(data.detail || "Unable to load market data."), {
      status: response.status,
    });
  return data;
}
function choicesOff() {
  queryId++;
  $("choices").hidden = true;
}
function showChoices(rows) {
  $("choices").replaceChildren(
    ...rows.map((row) => {
      const b = document.createElement("button"),
        span = document.createElement("span");
      b.type = "button";
      b.textContent = row.symbol;
      span.textContent = row.name + " · " + row.exchange;
      b.append(span);
      b.onclick = () => load(row.symbol);
      return b;
    }),
  );
  $("choices").hidden = !rows.length;
}
async function find(nameOnly = false) {
  const id = ++queryId;
  const text = $("query").value.trim();
  if (!text) return;
  const code = text.toUpperCase().replaceAll(".", "-");
  const ticker = /^[A-Z][A-Z0-9-]{0,14}$/.test(code);
  if (!nameOnly && ticker && code === text && code.length <= 6)
    return load(code, true);
  status("Searching listings…");
  try {
    const rows = await api("search?q=" + encodeURIComponent(text));
    if (id !== queryId) return;

    const exact = rows.find((r) => r.symbol === code);
    if (exact) return load(exact.symbol);
    if (rows.length === 1 && (!ticker || text !== code))
      return load(rows[0].symbol);
    if (rows.length) {
      showChoices(rows);
      status("Choose the matching US listing above.");
    } else if (ticker && !nameOnly) load(code);
    else status("No matching US equities. Try the exchange ticker.");
  } catch (e) {
    if (id !== queryId) return;
    if (!nameOnly && ticker && code.length <= 6) load(code);
    else status(e.message);
  }
}
$("query").oninput = choicesOff;
$("search").onsubmit = (e) => {
  e.preventDefault();
  find();
};
$("search").onkeydown = (e) => {
  if (e.key === "Escape") choicesOff();
};
document.addEventListener("click", (e) => {
  if (!$("search").contains(e.target)) choicesOff();
});

async function load(symbol, tryName = false) {
  choicesOff();
  const id = ++request;
  $("landing").hidden = true;
  scenarioId++;
  $("query").value = symbol;
  $("company").hidden = true;
  status("Fetching market history and evaluating " + symbol + "…");
  try {
    const data = await api("research/" + encodeURIComponent(symbol));
    if (id !== request) return;
    current = data;
    status("");
    $("company").hidden = false;
    history.replaceState(
      null,
      "",
      "?symbol=" + encodeURIComponent(data.symbol),
    );
    document.title = data.symbol + " · StockLens";
    $("ticker").textContent = data.symbol;
    updateSaved();
    $("exchange").textContent = data.exchange + " · USD";
    $("name").textContent = data.name;
    $("live-status").hidden = true;
    $("price").textContent = usd(data.quote?.price ?? data.last_close);
    $("quote-date").textContent = data.quote
      ? (data.quote.source || "Regular market") +
        " · " +
        new Date(data.quote.time).toLocaleString("en-US", {
          timeZone: "America/New_York",
          month: "short",
          day: "numeric",
          year: "numeric",
          hour: "numeric",
          minute: "2-digit",
        }) +
        " ET"
      : "Last available close · " + data.as_of;
    const backup = data.source !== "Yahoo Finance";
    const pricesOnly = data.return_basis === "price";
    const rebased = backup && !pricesOnly;
    $("provider").textContent = data.source;
    $("provider").href = {
      "Alpaca SIP": "https://alpaca.markets/data",
      "Alpaca IEX": "https://alpaca.markets/data",
      Tiingo: "https://www.tiingo.com/",
      EODHD: "https://eodhd.com/",
      Nasdaq:
        "https://www.nasdaq.com/market-activity/stocks/" +
        encodeURIComponent(data.symbol.replaceAll("-", ".").toLowerCase()) +
        "/historical",
      "Yahoo Finance":
        "https://finance.yahoo.com/quote/" +
        encodeURIComponent(data.symbol) +
        "/",
    }[data.source];
    $("chart-title").textContent = rebased
      ? "Total return index"
      : "Closing price";
    $("basis").textContent = rebased
      ? "Adjusted history rebased to the latest close. Includes distributions."
      : "Split-adjusted prices in USD. Price change excludes dividends.";
    $("return-basis").textContent = pricesOnly
      ? "Price returns exclude dividends"
      : "Adjusted for splits and dividends";
    $("source").textContent =
      (data.retry_after
        ? "Rate limited · Cached prices fetched " +
          new Date(data.fetched_at).toUTCString() +
          ". Retry in " +
          data.retry_after +
          " seconds. "
        : "") +
      (data.source.startsWith("Alpaca")
        ? data.source === "Alpaca IEX"
          ? "Personal · Alpaca IEX only. This close can differ from the consolidated market. "
          : "Personal · Alpaca SIP consolidated daily bars. "
        : backup
          ? data.source + " · Backup end-of-day data. "
          : "Yahoo Finance · Quotes may be delayed. ") +
      (data.as_of
        ? "Analysis uses the " +
          data.as_of +
          " close of " +
          usd(data.last_close) +
          "."
        : "Waiting for the first completed US session.");
    const ready = data.status === "ok";
    document.querySelector("nav").hidden = !ready;
    $("warning").hidden = true;
    tab(ready ? "overview" : "none");
    if (!ready) return;
    const q = data.quality,
      warnings = [];
    if (pricesOnly)
      warnings.push(
        "Returns, forecasts, backtests and risk estimates exclude dividends.",
      );
    if (q.stale_sessions)
      warnings.push(
        "Last available close is " +
          q.stale_sessions +
          (q.stale_sessions === 1 ? " session" : " sessions") +
          " behind the exchange calendar. Treat this report as historical.",
      );
    if (q.missing_count)
      warnings.push(
        q.missing_count +
          " missing session(s). Risk and forecasts use consecutive history since " +
          q.analysis_start +
          ".",
      );
    if (warnings.length) {
      $("warning").textContent = warnings.join(" ");
      $("warning").hidden = false;
    }
    overview(data);
    forecast(data.model, data.weekly);
    valuation(data);
    $("risk-form").reset();
    risk(data);
  } catch (e) {
    if (id === request) {
      $("company").hidden = true;
      if (tryName && e.status === 404) return find(true);
      status(e.message);
      $("landing").hidden = false;
    }
  }
}

function changeRange(range) {
  const all = current.history;
  const end = new Date(current.as_of + "T00:00:00Z");
  if (range !== "All") {
    const d = end.getUTCDate();
    end.setUTCDate(1);
    end.setUTCMonth(
      end.getUTCMonth() - parseInt(range) * (range.endsWith("Y") ? 12 : 1),
    );
    const last = new Date(
      Date.UTC(end.getUTCFullYear(), end.getUTCMonth() + 1, 0),
    );
    end.setUTCDate(Math.min(d, last.getUTCDate()));
  }
  const start = range === "All" ? all[0][0] : end.toISOString().slice(0, 10);
  const rows = all.filter((r) => r[0] >= start);
  const change = rows.at(-1)[1] / rows[0][1] - 1;
  $("change").innerHTML =
    '<b class="' +
    zone(change) +
    '">' +
    sign(change) +
    pct(change) +
    "</b><small>" +
    rows[0][0] +
    " – " +
    rows.at(-1)[0] +
    "</small>";
  for (const b of $("ranges").children)
    b.setAttribute("aria-pressed", b.textContent === range);
  plot(
    $("chart"),
    rows.map((r) => r[0]),
    [{ label: "Close", data: rows.map((r) => r[1]), color: teal }],
    usd,
    "Closing price in dollars",
    [],
    282,
  );
}
for (const button of $("ranges").children)
  button.onclick = () => changeRange(button.textContent);

function entryScreen(data) {
  const e = data.entry,
    h = e.history,
    price = data.last_close;
  const label =
    e.verdict === "Buy candidate"
      ? "positive"
      : e.verdict === "No buy"
        ? "negative"
        : "";
  const summary = `<div><small>Buy assessment · ${data.as_of} close</small><strong class="${label}">${e.verdict}</strong>${e.reason}</div>`;
  if (!h) {
    $("entry").innerHTML = summary;
    return;
  }
  const active = e.verdict === "Buy candidate";
  const gap =
    e.high == null
      ? null
      : price > e.high
        ? e.high / price - 1
        : price < e.low
          ? e.low / price - 1
          : 0;
  const range =
    e.high == null ? "No valid zone" : usd(e.low) + " – " + usd(e.high);
  const distance =
    gap == null
      ? "The zone is below the long-term trend."
      : gap === 0
        ? "Close is inside the zone."
        : sign(gap) + pct(gap) + " from the close to the nearest edge.";
  const record = h.trades
    ? `${h.positive} of ${h.trades} past entries gained after costs. Median return ${pct(h.median)}.`
    : "No completed entries.";
  $("entry").innerHTML = `<div class="entry-grid">${summary}
  <div><small>${active ? "Preferred buying range" : "Conditional buying range"}</small><strong>${range}</strong>${distance}</div>
  <div><small>21-session historical check</small><strong>${h.trades ? pct(h.positive / h.trades) : "—"} positive</strong>${record}</div></div>
  <details><summary>How to read this setup</summary>
  <p>The 50-day average (${usd(e.ma50)}) and the close must both exceed the 200-day average (${usd(e.ma200)}). The zone follows the 20-day average, scaled up and down by a factor of 1 plus half the daily volatility over 20 sessions. Only prices above the 200-day average qualify.</p>
  <p>This technical screen uses the last completed close and adjusted history scaled to that price. It is independent of the ML forecast and intrinsic value. Check the current quote before using a closing signal. A conditional range stays inactive until the trend and price tests pass.</p>
  <p>The historical check enters at the next close, holds for 21 sessions without overlapping positions and charges 0.1% each way. This is a descriptive replay, not a probability of profit. Small samples are especially uncertain.</p></details>`;
}

function outlook(m) {
  const b = m.interval;
  if (!b) return "";
  return `<p>${b.method} band · Target coverage 80%. ${b.coverage < 0.8 ? "The band missed its coverage target on the test. " : ""}Average test width ${pct(b.mean_test_width)}. The fixed baseline spanned ${pct(b.fixed_width)} with ${pct(b.fixed_coverage)} coverage.</p>`;
}

function overview(data) {
  entryScreen(data);
  changeRange("1Y");
  const rates = Object.values(data.annualized);
  const min = Math.min(0, ...rates),
    span = Math.max(0.001, ...rates) - min;
  $("returns").innerHTML =
    rates
      .map((v, i) => {
        const start = ((Math.min(0, v) - min) / span) * 100;
        const width = (Math.abs(v) / span) * 100;
        return (
          '<div class="bar"><span>' +
          (i + 1) +
          'Y</span><div><i style="width:' +
          width +
          "%;left:" +
          start +
          "%;background:" +
          (v < 0 ? "#ff738c" : teal) +
          '"></i></div><b class="' +
          zone(v) +
          '">' +
          pct(v) +
          "</b></div>"
        );
      })
      .join("") +
    (rates.includes(null)
      ? "<small>— Insufficient history for that anniversary.</small>"
      : "");
  const q = data.quality;
  $("stats").innerHTML = metrics([
    ["Last close", usd(data.last_close)],
    ["Current drawdown", pct(data.drawdown)],
    ["Annual volatility", pct(data.risk.annualized_volatility)],
    ["Worst drawdown", pct(data.risk.max_drawdown)],
    ["Consecutive sessions", q.contiguous_rows.toLocaleString()],
  ]);
  $("quality").textContent =
    q.rows.toLocaleString() +
    " daily prices since " +
    data.history[0][0] +
    ". " +
    (data.source === "Yahoo Finance"
      ? q.splits.length + " splits and " + q.dividends + " dividends reported. "
      : "") +
    q.missing_count +
    " internal gaps, " +
    q.invalid_bars +
    " invalid bars. Fetched " +
    new Date(data.fetched_at).toUTCString() +
    ". Snapshot " +
    data.snapshot_id.slice(0, 12) +
    ".";
}

function shortHistory(rows) {
  return (
    "<article><h2>More history needed</h2><p>This analysis requires " +
    rows +
    " consecutive closing prices. The provider supplied " +
    current.quality.contiguous_rows +
    " consecutive observations for this listing.</p></article>"
  );
}

function strategy(s) {
  if (!s) return "";
  return (
    "<article><h2>Historical strategy check</h2><p>" +
    s.start +
    " to " +
    s.end +
    " · " +
    s.windows +
    " complete windows. Hold shares when the forecast is positive and cash otherwise. Trade at the following close.</p>" +
    metrics([
      ["Strategy, net", pct(s.net_return)],
      ["Buy and hold, net", pct(s.buy_hold_return)],
      ["Time invested", pct(s.exposure)],
      ["Trades", s.trades],
    ]) +
    "<p>Cumulative returns assume " +
    pct(s.one_way_cost) +
    " per buy or sell including liquidation, zero interest on cash and no taxes. This rule does not use the valuation range.</p></article>"
  );
}

function forecast(m, weekly) {
  if (m.status !== "experimental") {
    $("forecast").innerHTML = shortHistory(m.required_rows);
    return;
  }
  const band = m.interval;
  const verdict =
    m.model === "Zero return"
      ? "The zero-return benchmark won validation. No directional edge was established."
      : m.mae >= m.zero_return_mae
        ? "The validation winner did not beat zero return on the final test."
        : "The validation winner achieved a lower final error than zero return. This may not persist.";
  $("forecast").innerHTML =
    (weekly?.interval
      ? "<article><h2>5-session return estimate · " +
        weekly.model +
        "</h2>" +
        metrics([
          ["Estimated return", pct(weekly.estimated_return)],
          [
            "80% empirical range",
            pct(weekly.interval.low) + " to " + pct(weekly.interval.high),
          ],
          ["Test coverage", pct(weekly.interval.coverage)],
          ["Test windows", weekly.test_windows],
        ]) +
        outlook(weekly) +
        "<p>Weekly test error " +
        pct(weekly.mae) +
        " vs. " +
        pct(weekly.zero_return_mae) +
        " for zero return. A shorter horizon generally reduces the spread. It does not imply a stronger directional signal.</p></article>"
      : "") +
    "<article><h2>21-session return estimate · " +
    m.model +
    "</h2>" +
    metrics([
      ["Estimated return", pct(m.estimated_return)],
      [
        "80% empirical range",
        band ? pct(band.low) + " to " + pct(band.high) : "—",
      ],
      ["Test coverage", pct(band?.coverage)],
      ["Test windows", m.test_windows],
    ]) +
    '<div class="notice">' +
    verdict +
    "</div>" +
    outlook(m) +
    "<p>Intervals use held-out calibration errors when enough history exists. Coverage is the share of test outcomes inside the estimated range.</p></article>" +
    "<article><h2>Forecasts vs. realized returns</h2><p>Frozen test from " +
    m.test_start +
    " through " +
    m.test_end +
    '. Dates below mark the end of each 21-session window.</p><div class="legend"><span><i style="background:' +
    teal +
    '"></i>Realized</span><span><i style="background:' +
    blue +
    '"></i>Predicted</span></div><div id="predictions"></div></article>' +
    "<article><h2>Walk-forward evaluation</h2><p>" +
    m.validation_windows +
    " validation windows across " +
    m.walk_forward_folds +
    " expanding folds. The lowest validation error determined the model before testing. Lower error is better.</p>" +
    table(
      ["Candidate", "Validation MAE", "Test MAE", "Test RMSE"],
      m.candidates.map((c) => [
        c.name,
        pct(c.validation_mae),
        pct(c.mae),
        pct(c.rmse),
      ]),
      m.model,
    ) +
    "<p>MAE is the average absolute forecast error. RMSE penalizes larger errors more heavily. Results measure prediction error, not trading profits.</p>" +
    "<details><summary>Training cutoffs and market regimes</summary>" +
    table(
      [
        "Last training label",
        "First forecast",
        "Final outcome",
        "Windows",
        "Selected model MAE",
      ],
      m.folds.map((f) => [
        f.training_end,
        f.start,
        f.end,
        f.windows,
        pct(f.mae[m.model]),
      ]),
    ) +
    table(
      ["Prior trend", "Windows", "Test MAE", "Zero MAE"],
      m.regimes.map((r) => [
        r.name,
        r.windows,
        pct(r.mae),
        pct(r.zero_return_mae),
      ]),
    ) +
    "</details></article>" +
    strategy(m.strategy);
  plot(
    $("predictions"),
    m.backtest.map((r) => r.end),
    [
      { label: "Realized", color: teal, data: m.backtest.map((r) => r.actual) },
      {
        label: "Predicted",
        color: blue,
        data: m.backtest.map((r) => r.predicted),
      },
    ],
    pct,
    "Test return predictions compared to outcomes",
  );
}

function valuation(data) {
  const f = data.fundamentals;
  $("dcf").reset();
  $("bridge").open = false;
  $("funding").textContent =
    (f.fiscal_end
      ? "Yahoo Finance · Fiscal year ended " + f.fiscal_end + ". "
      : "") + f.reason;
  $("bridge").hidden = f.status !== "ok";
  if (f.status === "ok") {
    const v = f.inputs;
    $("components").innerHTML = table(
      ["Component", "Annual input"],
      [
        ["Free cash flow", usd(v.free_cash_flow)],
        ["Net borrowing", usd(v.net_borrowing)],
        ["Preferred payments", usd(v.preferred_dividends)],
        ["Ordinary shares", v.shares.toLocaleString()],
      ],
    );
    $("dcf").elements.fcfe_per_share.value = Number(
      f.fcfe_per_share.toPrecision(8),
    );
  }
  scenario(data.valuation);
}
function scenario(v) {
  if (!v) {
    $("scenario").innerHTML =
      "<article><h2>Build a valuation scenario</h2><p>Supply a positive, sustainable annual free cash flow to equity (FCFE) per current share. Check debt issuance, preferred dividends and dilution against filings. Leave blank if a positive perpetuity is inappropriate.</p></article>";
    return;
  }
  const a = v.assumptions;
  const grid = v.sensitivity;
  $("scenario").innerHTML =
    "<article><h2>Discounted cash flow scenario</h2><p>Illustrative inputs, independent of the forecast model. Compare with the completed close of " +
    usd(v.last_close) +
    ".</p>" +
    metrics([
      ["Fair value per share", usd(v.fair_value)],
      ["Potential entry range", usd(v.entry_low) + " – " + usd(v.entry_high)],
      ["Value vs. close", pct(v.upside)],
      ["Terminal share", pct(v.terminal_weight)],
    ]) +
    "<p>The range applies " +
    pct(a.margin_high) +
    " and " +
    pct(a.margin_low) +
    " discounts to modeled value. Equity cash flow grows " +
    pct(a.growth) +
    " annually for " +
    a.years +
    " years, then " +
    pct(a.terminal_growth) +
    " in perpetuity, discounted at " +
    pct(a.cost_of_equity) +
    ".</p>" +
    '<div class="notice"></div></article><article><h2>Fair value sensitivity</h2><p>Rows change the required return. Columns change long-run growth.</p>' +
    table(
      ["Cost / growth", ...grid.slice(0, 3).map((c) => pct(c.terminal_growth))],
      [0, 3, 6].map((i) => [
        pct(grid[i].cost_of_equity),
        ...grid.slice(i, i + 3).map((c) => usd(c.fair_value)),
      ]),
    ) +
    "</article>";
  $("scenario").querySelector(".notice").textContent = v.warnings.join(" ");
  $("scenario")
    .querySelector("tbody tr:nth-child(2) td:nth-child(3)")
    .classList.add("center");
}
$("dcf").oninput = () => {
  scenarioId++;
  $("scenario").textContent =
    "Inputs changed. Recalculate to update the estimate.";
};
$("dcf").onsubmit = async (e) => {
  e.preventDefault();
  const token = ++scenarioId;
  const inputs = {};
  for (const [name, value] of new FormData(e.target))
    inputs[name] =
      Number(value) / (["fcfe_per_share", "years"].includes(name) ? 1 : 100);
  $("scenario").textContent = "Recalculating…";
  try {
    const v = await api(
      "valuation/" +
        encodeURIComponent(current.symbol) +
        "?as_of=" +
        current.as_of,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(inputs),
      },
    );
    if (token === scenarioId) scenario(v);
  } catch (err) {
    if (token === scenarioId) $("scenario").textContent = err.message;
  }
};

function risk(data) {
  const r = data.risk,
    s = data.simulation;
  $("risk-form").hidden = s.status !== "ok";
  if (s.status !== "ok") {
    $("risk-data").innerHTML = shortHistory(s.required_rows);
    return;
  }
  const end = s.bands.at(-1);
  $("risk-data").innerHTML =
    "<article><h2>Monte Carlo · " +
    s.horizon +
    " sessions</h2><p>" +
    s.paths.toLocaleString() +
    " paths starting at " +
    usd(s.initial_wealth) +
    ". Each resamples consecutive " +
    s.block_size +
    "-session blocks of historical adjusted returns with replacement. No fees or taxes.</p>" +
    metrics([
      ["5th percentile", usd(end.p05)],
      ["Median wealth", usd(end.p50)],
      ["95th percentile", usd(end.p95)],
      ["Paths ending in loss", pct(s.loss_probability)],
    ]) +
    '<div id="fan"></div><div class="legend"><span><i style="background:' +
    teal +
    '"></i>Median</span><span><i style="background:#4357a0"></i>25th–75th</span><span><i style="background:#26335e"></i>5th–95th</span></div><small>Trading sessions elapsed. Scenarios depend on the observed history and cannot capture unprecedented shocks.</small></article>' +
    "<article><h2>Historical risk</h2><p>" +
    r.observations.toLocaleString() +
    " daily returns since " +
    data.quality.analysis_start +
    " · " +
    pct(r.risk_free_rate) +
    " annual risk-free rate for Sharpe only.</p>" +
    metrics([
      ["Annual volatility", pct(r.annualized_volatility)],
      ["Sharpe ratio", r.sharpe == null ? "—" : r.sharpe.toFixed(2)],
      ["Daily VaR (95%)", pct(r.var_95)],
      ["Expected shortfall", pct(r.expected_shortfall_95)],
      ["Max drawdown", pct(r.max_drawdown)],
    ]) +
    "<p>Value at risk is the historical 95th percentile of one-day losses. Expected shortfall averages the worst 5%. Positive values indicate losses.</p>" +
    (r.trough_date
      ? "<small>Deepest decline from " +
        r.peak_date +
        " to " +
        r.trough_date +
        ". " +
        (r.recovery_date
          ? "Recovered " + r.recovery_date + "."
          : "No recovery in this history.") +
        "</small>"
      : "") +
    "</article>";
  plot(
    $("fan"),
    s.bands.map((b) => "Day " + b.day),
    ["p05", "p25", "p50", "p75", "p95"].map((k) => ({
      label: k.toUpperCase(),
      data: s.bands.map((b) => b[k]),
      color: k === "p50" ? teal : null,
    })),
    usd,
    "Simulated wealth by percentile",
    [
      [0, 4, "#26335e"],
      [1, 3, "#4357a0"],
    ],
  );
}
$("risk-form").onsubmit = async (e) => {
  e.preventDefault();
  const id = ++request;
  $("risk-data").textContent = "Simulating…";
  try {
    const data = await api(
      "research/" +
        encodeURIComponent(current.symbol) +
        "?horizon=" +
        $("horizon").value +
        "&risk_free_rate=" +
        Number($("rate").value) / 100,
    );
    if (id !== request) return;
    if (data.snapshot_id !== current.snapshot_id)
      throw Error(
        "The price history changed. Refresh the company before rerunning.",
      );
    risk(data);
  } catch (err) {
    if (id === request) $("risk-data").textContent = err.message;
  }
};
const updateSaved = personal ? () => {} : watchlist(load);
const initial = new URLSearchParams(location.search).get("symbol");
$("explore").onclick = () => {
  $("query").focus();
  $("query").select();
};
document
  .querySelectorAll("[data-symbol]")
  .forEach((button) => (button.onclick = () => load(button.dataset.symbol)));
if (initial) load(initial);
else status("");
