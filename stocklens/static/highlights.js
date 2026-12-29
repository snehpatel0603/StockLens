import { assess, withNews } from "./decision.js";
import { pct, sign, usd, zone } from "./charts.js";

const et = new Intl.DateTimeFormat("sv-SE", { timeZone: "America/New_York" });
const el = (id) => document.getElementById(id);
const top = (a, b) => b.change - a.change || a.symbol.localeCompare(b.symbol);

export function summarize(items, now = Date.now()) {
  const valid = items.filter(
    (x) =>
      x.price > 0 &&
      x.day &&
      x.data?.quality?.stale_sessions === 0 &&
      !x.data.retry_after &&
      now - Date.parse(x.day) <= 7 * 86400000,
  );
  const day = valid.reduce((day, x) => (x.day > day ? x.day : day), "");
  const current = valid.filter((x) => x.day === day);
  const moves = current.filter((x) => Number.isFinite(x.change));
  const gains = moves.filter((x) => x.change > 0).sort(top);
  const drops = moves.filter((x) => x.change < 0).sort((a, b) => top(b, a));
  const drawdowns = [],
    buys = [],
    pending = [];
  let screened = 0,
    highs = 0;
  for (const x of current) {
    const { facts: f, data, price } = x;
    if (!f?.as_of || !(now - Date.parse(f.as_of) <= 7 * 86400000)) continue;
    if (f.high > 0) highs++;
    if (f.high > 0 && price <= f.high * 0.8)
      drawdowns.push({ ...x, distance: price / f.high - 1 });
    if (!(data.closes?.length >= 200) || data.quality.contiguous_rows < 200)
      continue;
    const base = assess(
      { ...data, history: data.closes.map((v) => [null, v]) },
      f,
      price,
      now,
    );
    if (base.verdict === "Buy") {
      if (!x.news) {
        pending.push(x);
        continue;
      }
      if (withNews(base, x.news).verdict === "Buy") buys.push(x);
    }
    screened++;
  }
  drawdowns.sort((a, b) => a.distance - b.distance);
  return {
    day,
    current,
    moves,
    gains,
    drops,
    drawdowns,
    buys,
    pending,
    screened,
    highs,
  };
}

export function highlights(load, send) {
  const root = el("highlights");
  let frame;
  document.addEventListener("overview-open", schedule);
  function schedule() {
    if (!frame) frame = requestAnimationFrame(render);
  }
  function render() {
    frame = null;
    if (root.hidden || el("landing").hidden) return;
    const rows = Array.from(el("saved").rows);
    const items = rows.map((r) => r.summary).filter(Boolean);
    const s = summarize(items);
    const loading =
      items.some((x) => !x.finished || !x.facts) || s.pending.length;
    el("highlight-day").textContent = s.day
      ? new Date(s.day + "T12:00Z").toLocaleDateString("en-US", {
          month: "short",
          day: "numeric",
          year: "numeric",
          timeZone: "UTC",
        })
      : "";
    el("coverage").textContent =
      s.current.length +
      " of " +
      rows.length +
      " priced for this session · " +
      s.screened +
      " screened" +
      (loading ? " · Checking…" : "");
    el("breadth").hidden = !s.moves.length;
    const counts = [
      s.gains.length,
      s.moves.length - s.gains.length - s.drops.length,
      s.drops.length,
    ];
    const bars = root.querySelectorAll(".breadth-track i");
    counts.forEach((n, i) => {
      bars[i].style.flexGrow = n;
    });
    el("advancers").textContent = counts[0] + " up";
    el("unchanged").textContent = counts[1] + " flat";
    el("decliners").textContent = counts[2] + " down";
    for (const x of s.pending) {
      if (x.checking) continue;
      x.checking = true;
      const path = x.data.source.startsWith("Alpaca ")
        ? "news/"
        : "public-news/";
      send(path + encodeURIComponent(x.symbol))
        .catch(() => ({}))
        .then((news) => {
          x.news = news;
          schedule();
        });
    }
    const moves = (x) => [
      usd(x.price),
      sign(x.change) + pct(x.change),
      zone(x.change),
    ];
    function list(id, group, empty, format) {
      const container = el(id);
      const key = JSON.stringify([
        empty,
        !!loading,
        group.map((x) => [x.symbol, ...format(x)]),
      ]);
      if (container.dataset.rendered === key) return;
      container.dataset.rendered = key;
      const entries = group.map((x) => {
        const [detail, value, tone] = format(x);
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.code = x.symbol;
        b.onclick = () => {
          load(x.symbol);
          document.querySelector(".desk").scrollIntoView({ block: "start" });
        };
        const symbol = document.createElement("b"),
          info = document.createElement("small"),
          metric = document.createElement("span");
        symbol.textContent = x.symbol;
        info.textContent = detail;
        metric.textContent = value;
        metric.className = tone;
        b.append(symbol, info, metric);
        return b;
      });
      if (!entries.length) {
        const msg = document.createElement("p");
        msg.textContent = loading ? "Checking…" : empty;
        entries.push(msg);
      }
      if (entries.length > 3) {
        const more = document.createElement("details"),
          label = document.createElement("summary");
        label.textContent = "Show " + (entries.length - 3) + " more";
        more.open = !!container.querySelector("details[open]");
        more.append(label, ...entries.splice(3));
        entries.push(more);
      }
      const focused = container.contains(document.activeElement)
        ? document.activeElement
        : null;
      container.replaceChildren(...entries);
      if (focused) {
        const target = focused.dataset.code
          ? Array.from(container.querySelectorAll("button")).find(
              (b) => b.dataset.code === focused.dataset.code,
            )
          : container.querySelector("summary");
        target?.focus({ preventScroll: true });
      }
    }
    list(
      "opportunities",
      s.buys,
      s.screened
        ? "No matches among screened stocks."
        : "No current screens available.",
      (x) => [
        x.news.company?.available && x.news.market?.available
          ? "In range"
          : "Limited news",
        usd(x.price),
        "positive",
      ],
    );
    list(
      "declines",
      s.drops,
      s.moves.length ? "No declines." : "No changes available.",
      (x) => [
        x.change <= -0.03 ? "Down 3%+" : usd(x.price),
        pct(x.change),
        "negative",
      ],
    );
    list(
      "gains",
      s.gains,
      s.moves.length ? "No gains." : "No changes available.",
      moves,
    );
    list(
      "drawdowns",
      s.drawdowns,
      s.highs ? "None among available highs." : "No recent highs available.",
      (x) => [usd(x.price), pct(x.distance), "negative"],
    );
  }
  function quote(row, data, trade, change) {
    const item = row.summary;
    if (!item) return;
    item.data = data;
    item.finished = true;
    item.price = trade?.price ?? data?.last_close;
    item.day = trade ? et.format(new Date(trade.time)) : data?.as_of;
    item.change = change;
    schedule();
  }
  return {
    schedule,
    quote,
    show(active) {
      root.hidden = !active;
      if (!active) {
        for (const id of ["opportunities", "declines", "gains", "drawdowns"]) {
          el(id).replaceChildren();
          delete el(id).dataset.rendered;
        }
        el("coverage").textContent = "";
        el("breadth").hidden = true;
      }
      el("back-overview").hidden = !active;
      if (active) schedule();
    },
  };
}
