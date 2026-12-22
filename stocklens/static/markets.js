const cards = document.getElementById("market-cards");
const hours = document.getElementById("market-hours");
const element = (tag, content, cls = "") => {
  const e = document.createElement(tag);
  e.textContent = content;
  e.className = cls;
  return e;
};
const clock = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "America/New_York",
});

function spark(values, previous, index, times) {
  const min = Math.min(previous, ...values),
    max = Math.max(previous, ...values);
  const y = (v) => (max === min ? 19 : 34 - (30 * (v - min)) / (max - min));
  const points = values
    .map(
      (v, i) =>
        (
          3 +
          194 *
            (times
              ? (times[i] - times[0]) / (times.at(-1) - times[0])
              : i / (values.length - 1))
        ).toFixed(2) +
        "," +
        y(v).toFixed(2),
    )
    .join(" ");
  const base = y(previous);
  const above = "#5de3c2",
    below = "#ff8299";
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 200 38");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  svg.innerHTML = `<defs><linearGradient id="market-color-${index}" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="0" y2="38">
  <stop offset="${base / 38}" stop-color="${above}"/><stop offset="${base / 38}" stop-color="${below}"/></linearGradient></defs>
  <path d="M0 ${base}H200" stroke="#7381a4" stroke-dasharray="3 3"/>
  <polygon points="3,${base} ${points} 197,${base}" fill="url(#market-color-${index})" opacity=".15"/>
  <polyline points="${points}" stroke="url(#market-color-${index})" stroke-width="2" stroke-linejoin="round" fill="none"/>
  <circle cx="197" cy="${y(values.at(-1))}" r="2.8" fill="${values.at(-1) >= previous ? above : below}"/>`;
  return svg;
}

function card(q, index) {
  const box = element("a", "", "market-card");
  box.href = q.url;
  box.target = "_blank";
  box.rel = "noopener noreferrer";
  box.append(element("b", q.name));
  if (!q.values?.length) {
    box.append(element("small", "Quote unavailable"));
    return box;
  }
  const digits = q.name === "CAD/USD" ? 4 : 2;
  const fmt = (v, sign = false) =>
    v.toLocaleString("en-US", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
      signDisplay: sign ? "exceptZero" : "auto",
    });
  const price = q.values.at(-1);
  const delta = price - q.previous;
  const change = q.previous
    ? fmt(delta, true) +
      " (" +
      (delta > 0 ? "+" : "") +
      ((100 * delta) / q.previous).toFixed(2) +
      "%)"
    : "Change unavailable";
  box.title =
    q.source + (q.previous ? " · Previous close " + fmt(q.previous) : "");
  box.append(
    q.values.length > 1
      ? spark(q.values, q.previous ?? q.values[0], index, q.times)
      : element("small", "First observation"),
    element("strong", fmt(price)),
    element(
      "span",
      change,
      !q.previous || !delta ? "" : delta > 0 ? "positive" : "negative",
    ),
    element(
      "small",
      (q.cached ? "Cached · " : "") + clock.format(new Date(q.time)) + " ET",
    ),
  );
  return box;
}

let snapshot,
  received,
  timer,
  pending = false;
function countdown() {
  if (!snapshot) return;
  const now = Date.parse(snapshot.now) + performance.now() - received;
  hours.replaceChildren(
    ...Object.entries(snapshot.sessions).map(([name, s]) => {
      const minutes = Math.ceil((Date.parse(s.next) - now) / 60000);
      if (minutes <= 0) return element("span", name + " · Updating…");
      const days = Math.floor(minutes / 1440),
        h = Math.floor((minutes % 1440) / 60);
      const left =
        (days ? days + "d " : "") + (h ? h + "h " : "") + (minutes % 60) + "m";
      return element(
        "span",
        name + (s.open ? " open · Closes in " : " closed · Opens in ") + left,
        s.open ? "is-open" : "",
      );
    }),
  );
}
async function refresh() {
  if (pending) return;
  clearTimeout(timer);
  pending = true;
  let delay = 180000;
  try {
    if (document.hidden) return;
    const response = await fetch("/api/markets", {
      credentials: "omit",
      cache: "no-store",
    });
    if (!response.ok) throw Error();
    snapshot = await response.json();
    received = performance.now();
    document.querySelector(".market-head small").textContent = [
      ...new Set(snapshot.quotes.filter((q) => q.values).map((q) => q.source)),
      "May be delayed",
    ].join(" · ");
    countdown();
    const scroll = cards.scrollLeft;
    cards.replaceChildren(...snapshot.quotes.map(card));
    cards.scrollLeft = scroll;
    for (const session of Object.values(snapshot.sessions))
      delay = Math.min(
        delay,
        Math.max(
          5000,
          Date.parse(session.next) - Date.parse(snapshot.now) + 1000,
        ),
      );
  } catch {
    snapshot = null;
    hours.textContent = "Market update unavailable · Retrying";
    delay = 60000;
  } finally {
    pending = false;
    timer = setTimeout(refresh, delay);
  }
}
setInterval(countdown, 15000);
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) refresh();
});
refresh();
