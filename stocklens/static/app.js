import { groqBrief } from "./groq.js";
import { createBrief } from "./brief.js";
import { renderForecast } from "./forecast.js";
import { watchlist, startLive } from "./watchlist.js";
import { factsFor, eventDate } from "./facts.js";
import { newsPanel } from "./news.js";
import {
  business,
  entryToday,
  peerScreen,
  assess,
  outcome,
  withNews,
  withLearning,
} from "./decision.js";
import { plot, usd, pct, sign, zone, teal } from "./charts.js";

const $ = (id) => document.getElementById(id);
let current,
  request = 0,
  queryId = 0,
  facts,
  range = "1Y",
  ticks = [],
  lastTrade;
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

const brief = createBrief();
let news, filings, forecast, aiLearning;
const watchNews = newsPanel(
  api,
  (result) => {
    news = result;
    decision();
  },
  (data) => {
    filings = data;
    decision();
  },
);
async function load(symbol, tryName = false) {
  brief.reset();
  $("groq").hidden = true;
  filings = forecast = aiLearning = undefined;
  watchNews(null);
  news = null;
  choicesOff();
  const id = ++request;
  $("landing").hidden = true;

  $("query").value = symbol;
  $("company").hidden = true;
  status("Loading " + symbol + "…");
  try {
    const data = await api("dashboard/" + encodeURIComponent(symbol));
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
    const pricesOnly = data.return_basis === "price";
    $("provider").textContent = data.source;
    $("provider").href = {
      "Alpaca SIP": "https://alpaca.markets/data",
      "Alpaca IEX": "https://alpaca.markets/data",
      Finviz: "https://finviz.com/stock?t=" + encodeURIComponent(data.symbol),
      Tiingo: "https://www.tiingo.com/",
      EODHD: "https://eodhd.com/",
      Nasdaq:
        "https://www.nasdaq.com/market-activity/stocks/" +
        encodeURIComponent(data.symbol.replaceAll("-", ".").toLowerCase()) +
        "/historical",
    }[data.source];
    $("source").textContent =
      data.source +
      " · Daily history through " +
      (data.as_of || "first close pending");
    $("overview").hidden = data.status !== "ok";
    $("warning").hidden = true;
    if ($("overview").hidden) return;
    if (data.quality.stale_sessions || data.retry_after) {
      $("warning").textContent =
        "Daily prices may be outdated. Verify the closing date before acting.";
      $("warning").hidden = false;
    }
    $("return-basis").textContent = pricesOnly
      ? "Price returns exclude dividends"
      : "Adjusted for splits and dividends";
    renderForecast(api, data, () => id === request).then((result) => {
      if (id === request) {
        forecast = result ?? null;
        groqBrief(api, data.symbol, () => id === request).then((context) => {
          if (
            id !== request ||
            !context ||
            !forecast ||
            context.source !== forecast.source ||
            context.as_of !== forecast.as_of ||
            context.close !== forecast.close
          )
            return;
          aiLearning =
            context.tone === "negative"
              ? context.experiment?.map((row) => row.learning)
              : undefined;
          decision();
        });
        decision();
      }
    });
    news = { loading: true };
    watchNews(data.symbol, !data.source.startsWith("Alpaca "));
    facts = null;
    $("peer-line").hidden = $("peer-detail").hidden = true;
    lastTrade = null;
    ticks = (data.minutes || []).map(([t, v]) => [Date.parse(t), v]);
    range = ticks.length || data.quote?.source === "Alpaca IEX" ? "Live" : "1Y";
    $("ranges").firstElementChild.hidden = range !== "Live";
    if (data.quote) {
      if (data.quote.source === "Alpaca IEX")
        ticks = ticks.filter(([ts]) => ts < Date.parse(data.quote.time));
      record(data.quote);
    }
    draw();
    details();
    decision();
    factsFor(data.symbol).then((result) => {
      if (current !== data) return;
      facts = result;
      showPeer(result, data, id);
      details();
      decision();
    });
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
  } catch (e) {
    if (id === request) {
      $("company").hidden = true;
      if (tryName && [404, 502].includes(e.status)) return find(true);
      status(e.message);
      $("landing").hidden = false;
      document.dispatchEvent(new Event("overview-open"));
    }
  }
}

const timeLabel = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  timeZone: "America/New_York",
  hourCycle: "h23",
});
function record(trade) {
  const time = Date.parse(trade.time);
  if (!Number.isFinite(time) || !(trade.price > 0)) return;
  if (lastTrade && time <= Date.parse(lastTrade.time)) return;
  lastTrade = trade;
  if (trade.source === "Alpaca IEX") {
    $("ranges").firstElementChild.hidden = false;
    // Keep one evolving price per minute so five-second polling does not stretch the time axis.
    const minute = Math.floor(time / 60000);
    if (ticks.length && Math.floor(ticks.at(-1)[0] / 60000) === minute)
      ticks[ticks.length - 1] = [time, trade.price];
    else if (!ticks.length || time > ticks.at(-1)[0])
      ticks.push([time, trade.price]);
    if (ticks.length > 400) ticks.shift();
  }
}
document.addEventListener("stock-trade", ({ detail }) => {
  if (!current || current.symbol !== detail.symbol || current.status !== "ok")
    return;
  if (detail.trade.source === "Alpaca IEX" && !ticks.length && !lastTrade)
    range = "Live";
  const old = lastTrade;
  record(detail.trade);
  if (old !== lastTrade) {
    draw();
    decision();
  }
});

function draw() {
  const live = range === "Live";
  let rows;
  if (live) {
    rows = ticks.map(([time, value]) => [timeLabel.format(time), value]);
    $("chart-title").textContent = "Live price";
    $("basis").textContent =
      "IEX · Eastern time · Completed minute prices and trades observed while open. Change from the last close.";
  } else {
    const end = new Date(current.as_of + "T00:00:00Z");
    if (range !== "All") {
      const day = end.getUTCDate();
      end.setUTCDate(1);
      end.setUTCMonth(
        end.getUTCMonth() - parseInt(range) * (range.endsWith("Y") ? 12 : 1),
      );
      end.setUTCDate(
        Math.min(
          day,
          new Date(
            Date.UTC(end.getUTCFullYear(), end.getUTCMonth() + 1, 0),
          ).getUTCDate(),
        ),
      );
    }
    const start =
      range === "All" ? current.history[0][0] : end.toISOString().slice(0, 10);
    rows = current.history.filter((r) => r[0] >= start);
    if (
      lastTrade &&
      new Date(lastTrade.time).toLocaleDateString("sv-SE", {
        timeZone: "America/New_York",
      }) > current.as_of
    )
      rows.push([
        timeLabel.format(new Date(lastTrade.time)) + " ET",
        lastTrade.price,
      ]);
    $("chart-title").textContent = "Price history";
    $("basis").textContent =
      (current.return_basis === "total"
        ? "Dividend-adjusted history scaled to the latest close. "
        : "Split-adjusted closing prices. ") +
      (rows.at(-1)[0].endsWith("ET") ? "Last point is the latest trade." : "");
  }
  if (!rows.length) return;
  const delta = rows.at(-1)[1] / (live ? current.last_close : rows[0][1]) - 1;
  $("change").replaceChildren();
  const value = document.createElement("b"),
    label = document.createElement("small");
  value.className = zone(delta);
  value.textContent = sign(delta) + pct(delta);
  label.textContent = live
    ? "vs last close · " + usd(rows.at(-1)[1])
    : rows[0][0] + " – " + rows.at(-1)[0];
  $("change").append(value, label);
  for (const b of $("ranges").children)
    b.setAttribute("aria-pressed", b.textContent === range);
  plot(
    $("chart"),
    rows.map((r) => r[0]),
    [{ label: "Price", data: rows.map((r) => r[1]), color: teal }],
    usd,
    "Prices in USD, latest " + usd(rows.at(-1)[1]),
    [],
    255,
  );
}
for (const b of $("ranges").children)
  b.onclick = () => {
    range = b.textContent;
    draw();
  };

async function showPeer(f, data, id) {
  const detail = $("peer-detail"),
    line = $("peer-line");
  const candidates =
    f.forward > 0 && business(f) !== "Limited data" ? (f.peers ?? []) : [];
  const peers = await Promise.all(
    candidates.slice(0, 3).map((m) => factsFor(m.symbol)),
  );
  if (current !== data || request !== id) return;
  const { count, pick } = peerScreen(f, peers);
  detail.hidden = false;
  if (!pick) {
    detail.textContent = count
      ? "No clear alternative among " +
        count +
        (count === 1 ? " comparable peer in " : " comparable peers in ") +
        f.industry +
        "."
      : "Insufficient comparable industry data to suggest another company.";
    return;
  }
  const { p, meta, edges } = pick;
  const link = document.createElement("a");
  link.href = "?symbol=" + encodeURIComponent(p.symbol);
  link.textContent = p.symbol;
  link.title = meta.name + " · " + f.industry;
  link.setAttribute(
    "aria-label",
    "Research " + meta.name + " (" + p.symbol + ")",
  );
  line.replaceChildren("Compare ", link, " · " + edges.join(", "));
  line.hidden = false;
  const metrics = (x) =>
    x.symbol +
    " · Sales growth " +
    x.revenue_growth.toFixed(1) +
    "% · EPS growth " +
    x.eps_growth.toFixed(1) +
    "% · Forward P/E " +
    x.forward.toFixed(1) +
    "×";
  detail.replaceChildren(
    meta.name + " · " + f.industry + " · " + p.source,
    document.createElement("br"),
    metrics(p),
    document.createElement("br"),
    metrics(f),
  );
}

function decision() {
  const price = lastTrade?.price ?? current.last_close;
  const {
    verdict,
    range: zonePrices,
    reasons,
    impact,
    positives,
    concerns,
  } = withLearning(
    withNews(assess(current, facts, price), news),
    forecast?.tracking?.learning,
    aiLearning,
  );
  if (
    facts &&
    news &&
    !news.loading &&
    filings !== undefined &&
    forecast !== undefined
  )
    brief.update({
      symbol: current.symbol,
      verdict,
      positives,
      concerns,
      impact,
      facts,
      news,
      filings,
      forecast,
    });
  $("news-impact").hidden = !impact;
  $("news-impact").textContent = impact || "";
  const tone =
    verdict === "No Buy" ? "negative" : verdict === "Buy" ? "positive" : "wait";
  $("signal").className = tone;
  $("signal").textContent = verdict;
  const quality = business(facts);
  $("quality-answer").textContent = quality;
  $("quality-answer").className =
    quality === "Strong"
      ? "positive"
      : quality === "Weak"
        ? "negative"
        : quality === "Mixed"
          ? "wait"
          : "";
  $("timing-answer").textContent = entryToday(
    current,
    price,
    zonePrices,
    verdict,
  );
  $("timing-answer").className = tone;
  $("range-label").textContent =
    verdict === "No Buy" ? "Buying range · High risk" : "Buying range";
  $("buy-zone").className = verdict === "No Buy" ? "negative" : "";
  $("buy-zone").textContent = zonePrices
    ? zonePrices.map(usd).join(" – ")
    : "Need 21 closes";
  const lo = facts?.low,
    hi = facts?.high;
  $("year-range").textContent =
    lo && hi ? usd(lo) + " – " + usd(hi) : facts ? "Unavailable" : "Loading…";
  $("track").hidden = !(hi > lo);
  if (hi > lo)
    $("track").firstElementChild.style.left =
      Math.max(0, Math.min(100, ((price - lo) / (hi - lo)) * 100)) + "%";
  $("why").replaceChildren(
    ...reasons.slice(0, 1).map((text) => {
      const li = document.createElement("li");
      li.textContent = text;
      return li;
    }),
  );
  $("all-reasons").textContent = reasons.slice(1).join(" ");
}

function details() {
  const f = facts || {};
  const growth = (n) => (Number.isFinite(n) ? sign(n) + pct(n / 100) : "—");
  const ratio = (n) => (n > 0 ? n.toFixed(2) + "×" : "—");
  const cap = f.cap && f.cap !== "n/a" ? "$" + f.cap : "—";
  const stats = [
    ["P/E", ratio(f.pe)],
    ["Forward P/E", ratio(f.forward)],
    ["Dividend yield", f.yield == null ? "—" : pct(f.yield / 100)],
    ["Market cap", cap],
    ["Market cap · 1Y", growth(f.cap_growth)],
    ["Revenue · 1Y", growth(f.revenue_growth)],
    ["EPS · 1Y", growth(f.eps_growth)],
    ["Profit per share", usd(f.eps)],
  ];
  $("company-facts").replaceChildren(
    ...stats.map(([key, val]) => {
      const box = document.createElement("div"),
        title = document.createElement("small"),
        amount = document.createElement("b");
      title.textContent = key;
      amount.textContent = val;
      if (key.endsWith("1Y") && val !== "—")
        amount.className = val.startsWith("-") ? "negative" : "positive";
      box.append(title, amount);
      return box;
    }),
  );
  $("fact-source").textContent = f.source
    ? f.source + " · " + f.as_of + " · — means unavailable or not applicable."
    : facts
      ? "Company data unavailable."
      : "Loading company data…";
  $("event").textContent = eventDate(f);
  const table = document.createElement("table");
  const head = table.createTHead().insertRow();
  for (const title of ["Reported", "EPS estimate", "Actual EPS", "Result"]) {
    const th = document.createElement("th");
    th.textContent = title;
    head.append(th);
  }
  const body = table.createTBody();
  for (const q of f.quarters || []) {
    const row = body.insertRow();
    const result = outcome(q);
    const eps = (n) =>
      Number.isFinite(n)
        ? "$" +
          n.toLocaleString("en-US", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 4,
          })
        : "—";
    for (const val of [q.date, eps(q.estimate), eps(q.actual), result])
      row.insertCell().textContent = val;
    row.cells[3].className =
      result === "Beat" ? "positive" : result === "Miss" ? "negative" : "";
  }
  $("quarters").replaceChildren(table);
  $("quarter-source").textContent = f.quarter_source
    ? f.quarter_source +
      " · Earnings per share vs analyst estimates. Adjusted EPS may differ from reported profit per share."
    : facts
      ? "Quarterly comparisons unavailable."
      : "Checking estimates…";
}
const updateSaved = personal ? () => {} : watchlist(load);
$("back-overview").onclick = (event) => {
  event.preventDefault();
  request++;
  watchNews(null);
  brief.reset();
  current = null;
  $("company").hidden = true;
  $("landing").hidden = false;
  $("ticker").textContent = $("query").value = "";
  document.title = "StockLens · Equity research";
  history.replaceState(null, "", "/");
  updateSaved();
  document.dispatchEvent(new Event("overview-open"));
  $("highlights").scrollIntoView({ block: "start" });
};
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
