import { outcome } from "./decision.js";
import { usd } from "./charts.js";

const requests = new Map();
export function factsFor(symbol) {
  const old = requests.get(symbol);
  if (old && Date.now() - old.at < 1800000) return old.result;
  const prefix = location.pathname === "/personal/" ? "/personal" : "";
  const result = fetch(prefix + "/api/facts/" + encodeURIComponent(symbol), {
    cache: "no-store",
  })
    .then(async (r) => {
      if (!r.ok) throw Error();
      return r.json();
    })
    .catch(() => {
      requests.delete(symbol);
      return { quarters: [] };
    });
  requests.set(symbol, { at: Date.now(), result });
  return result;
}

export function eventDate(f) {
  if (!f.earnings_date) return "Date unknown";
  return (
    (f.earnings_date < f.today ? "Last " : f.estimated ? "Est. " : "Next ") +
    f.earnings_date
  );
}

export function watchFacts(row) {
  const low = row.insertCell(),
    high = row.insertCell();
  low.textContent = high.textContent = "…";
  const event = document.createElement("small");
  const results = document.createElement("small");
  row.cells[0].append(event);
  high.append(results);
  factsFor(row.dataset.symbol).then((f) => {
    if (!row.isConnected) return;
    row.dataset.low = f.low || "";
    row.dataset.high = f.high || "";
    low.textContent = usd(f.low);
    high.textContent = usd(f.high);
    event.textContent = eventDate(f);
    const scores = (f.quarters || []).map(outcome);
    results.textContent =
      scores
        .map((s) => ({ Beat: "↑", Miss: "↓", Met: "=", Unknown: "?" })[s])
        .join(" ") || "—";
    results.title = "EPS, newest first · " + scores.join(", ");
    results.setAttribute("aria-label", results.title);
    high.append(results);
  });
}
