import { learningLabel } from "./forecast.js";
import { pct, sign } from "./charts.js";
const el = (id) => document.getElementById(id);
function add(root, tag, text) {
  const item = document.createElement(tag);
  item.textContent = text;
  root.append(item);
  return item;
}

function comparison(rows) {
  const details = el("groq-test");
  if (!rows?.length) return;
  details.hidden = false;
  el("groq-anchor").textContent =
    "First estimates from " +
    rows[0].origin +
    " · Average errors use only completed pairs from the past year. Lower is better.";
  for (const r of rows)
    if (r.learning)
      add(
        el("groq-results"),
        "p",
        learningLabel(r.learning, r.days + "-day AI"),
      );
  const table = add(el("groq-results"), "table", "");
  const head = table.createTHead().insertRow();
  for (const h of [
    "Period",
    "StockLens",
    "With AI",
    "Pending",
    "Scored",
    "Base error",
    "AI error",
  ])
    add(head, "th", h);
  const body = table.createTBody();
  for (const r of rows) {
    const tr = body.insertRow();
    for (const value of [
      r.days + " days",
      sign(r.base) + pct(r.base),
      sign(r.adjusted) + pct(r.adjusted),
      r.pending,
      r.scored,
      pct(r.base_error),
      pct(r.adjusted_error),
    ])
      add(tr, "td", value);
  }
}

export async function groqBrief(api, symbol, active) {
  const root = el("groq"),
    status = el("groq-status"),
    points = el("groq-points"),
    sources = el("groq-evidence");
  root.hidden = false;
  el("groq-model").textContent = "Groq";
  status.textContent = "Reviewing public company data and headlines…";
  for (const id of ["groq-sources", "groq-test"]) {
    el(id).hidden = true;
    el(id).open = false;
  }
  for (const n of [points, sources, el("groq-results")]) n.replaceChildren();
  let data;
  try {
    data = await api("context/" + encodeURIComponent(symbol), {
      method: "POST",
      headers: { "X-StockLens": "1" },
    });
  } catch {
    data = { status: "unavailable" };
  }
  if (!active()) return;
  if (data.status === "disabled") {
    root.hidden = true;
    return;
  }
  if (data.status !== "ok") {
    status.textContent =
      "Groq is unavailable. The StockLens research brief and forecasts still work.";
    return;
  }
  const time = new Date(data.generated).toLocaleString("en-US", {
    timeZone: "America/New_York",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
  el("groq-model").textContent = "Groq · " + data.model + " · " + time + " ET";
  status.textContent =
    "Company news looks " +
    data.tone +
    (data.news_id ? " [" + data.news_id + "]" : "") +
    ". AI selected these sources. Headlines can be unverified and insider trades do not establish motives.";
  el("groq-sources").hidden = false;
  for (const row of data.evidence) {
    const li = add(sources, "li", row.source + " · ");
    li.tabIndex = -1;
    if (row.link?.startsWith("https://")) {
      const link = add(li, "a", row.text);
      link.href = row.link;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    } else li.append(document.createTextNode(row.text));
  }
  data.points.forEach((point, i) => {
    const section = add(points, "section", "");
    add(
      section,
      "strong",
      { driver: "Main driver", risk: "Downside risk", watch: "What to watch" }[
        point.field
      ] ?? ["Main driver", "Downside risk", "What to watch"][i],
    );
    add(section, "p", point.text);
    const cite = add(
      section,
      "button",
      "[" + point.id + "] " + data.evidence[point.id - 1].source,
    );
    cite.type = "button";
    cite.onclick = () => {
      el("groq-sources").open = true;
      sources.children[point.id - 1].focus();
    };
  });
  comparison(data.experiment);
  return data;
}
