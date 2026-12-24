import { usd, pct, sign, zone } from "./charts.js";

const el = (id) => document.getElementById(id);
function add(parent, tag, text, css = "") {
  const item = document.createElement(tag);
  item.textContent = text;
  item.className = css;
  parent.append(item);
  return item;
}
export async function renderForecast(api, data, active) {
  const status = el("forecast-status"),
    cards = el("forecast-cards"),
    errors = el("forecast-errors");
  el("scorecard").hidden = true;
  cards.replaceChildren();
  errors.replaceChildren();
  el("forecast-details").hidden = true;
  status.textContent = "Testing forecasts against past closes…";
  let report;
  try {
    report = await api("forecast/" + encodeURIComponent(data.symbol));
  } catch {
    report = {};
  }
  if (!active()) return;
  if (report.status === "insufficient_history") {
    status.textContent =
      "Forecasts need " +
      report.required +
      " consecutive closes. This series has " +
      report.available +
      ".";
    return;
  }
  if (
    report.status !== "ok" ||
    report.symbol !== data.symbol ||
    report.source !== data.source ||
    report.as_of !== data.as_of ||
    report.close !== data.last_close
  ) {
    status.textContent =
      report.status === "stale"
        ? "Waiting for the latest completed close."
        : "Forecast unavailable. Refresh the analysis to retry.";
    return;
  }
  const price = report.return_basis === "price";
  status.textContent =
    (price ? "Price returns" : "Total returns including dividends") +
    " from the " +
    report.as_of +
    " close of " +
    usd(report.close) +
    ".";
  for (const f of report.forecasts) {
    const card = add(cards, "section", "");
    add(card, "strong", f.days + " days");
    if (f.status !== "ok") {
      add(card, "p", "Too few completed tests.");
      continue;
    }
    add(card, "small", "Through " + f.target);
    add(
      card,
      "b",
      sign(f.estimated_return) + pct(f.estimated_return),
      zone(f.estimated_return),
    );
    if (price)
      add(
        card,
        "div",
        usd(report.close * (1 + f.estimated_return)) + " estimated price",
      );
    add(
      card,
      "div",
      Math.round(f.positive_probability * 100) + "% chance of gain",
    );
    add(card, "small", "Range " + pct(f.lower) + " to " + pct(f.upper));
    const profile = report.tracking?.learning?.find((r) => r.days === f.days);
    if (profile)
      add(card, "small", learningLabel(profile, "ML"), "forecast-label");
    const test = f.backtest;
    const label =
      test.nonoverlapping < 10
        ? "Limited history"
        : test.mae < test.flat_mae
          ? "Beat no change"
          : "No edge over no change";
    add(card, "small", label, "forecast-label");
    const row = add(errors, "tr", "");
    for (const v of [
      f.days + " days",
      pct(test.mae),
      pct(test.original_mae),
      pct(test.flat_mae),
      test.nonoverlapping,
    ])
      add(row, "td", v);
  }
  const names = {
    insider_buys: "reported purchases",
    insider_sales: "reported sales",
    large_buys: "large purchase count",
    volume: "relative volume",
    earnings_yield: "earnings yield",
    eps_growth: "annual EPS growth",
  };
  el("forecast-inputs").textContent =
    "Latest inputs include " +
    [
      "momentum",
      "volatility",
      "drawdown",
      ...report.features.map((k) => names[k]),
    ].join(", ") +
    ". Historical earnings may include revisions.";
  el("forecast-details").hidden = false;
  scorecard(report);
  return report;
}

function table(id, head, rows) {
  const root = el(id);
  root.replaceChildren();
  if (!rows.length) return;
  const t = add(root, "table", "");
  const tr = t.createTHead().insertRow();
  for (const title of head) add(tr, "th", title);
  const body = t.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const v of values) add(row, "td", v);
  }
}

function scorecard(report) {
  const t = report.tracking;
  if (!t || t.status === "disabled") return;
  el("scorecard").hidden = false;
  el("ledger-details").hidden = t.status !== "ok";
  el("ledger-metrics").replaceChildren();
  el("ledger-signals").textContent = "";
  el("ledger-count").textContent = "";
  if (t.status !== "ok") {
    el("ledger-status").textContent =
      "Saving this forecast could not be confirmed. Please try again later.";
    return;
  }
  el("ledger-count").textContent =
    t.completed + " scored · " + t.pending + " pending";
  el("ledger-status").textContent =
    report.symbol +
    " · " +
    report.source +
    " · Past year. " +
    (t.completed
      ? "Results use recorded forecasts only. "
      : "No outcomes yet. ") +
    (t.next ? "Earliest pending close " + t.next + "." : "");
  table(
    "ledger-metrics",
    [
      "Horizon",
      "Scored",
      "Direction correct",
      "Avg. error",
      "Flat error",
      "Excess vs SPY",
      "Matched",
    ],
    t.metrics.map((r) => [
      r.days + " days",
      r.count,
      pct(r.accuracy),
      pct(r.mae),
      pct(r.flat_mae),
      pct(r.excess),
      r.matched,
    ]),
  );
  el("ledger-signals").textContent = t.signals
    .map(
      (s) =>
        s.label +
        " " +
        s.hits +
        "/" +
        s.count +
        " hits (" +
        pct(s.hits / s.count) +
        ")",
    )
    .join(" · ");
  table(
    "ledger-history",
    [
      "Issued (ET)",
      "Base close",
      "Target",
      "Screen",
      "Forecast",
      "Actual",
      "SPY",
    ],
    t.latest.map((r) => [
      new Date(r.issued).toLocaleString("en-US", {
        timeZone: "America/New_York",
        dateStyle: "short",
        timeStyle: "short",
      }),
      r.origin,
      r.target,
      r.verdict || "—",
      pct(r.estimate),
      r.actual == null ? "Pending" : pct(r.actual),
      pct(r.spy),
    ]),
  );
}

export function learningLabel(p, name) {
  const label = name + " · ";
  if (p.status === "collecting")
    return (
      label +
      p.count +
      " eligible outcomes · Learning needs at least 36 across separate periods."
    );
  if (p.status !== "active")
    return (
      label +
      "Original estimate retained after " +
      p.tested +
      " validation cases."
    );
  return (
    label +
    "Adjusted " +
    sign(p.estimate) +
    pct(p.estimate) +
    " · " +
    pct(p.probability) +
    " chance of gain · Tested on " +
    p.tested +
    " later outcomes."
  );
}
