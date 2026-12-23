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
}
