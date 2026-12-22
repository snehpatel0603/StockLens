// All series share the same ordered observations. Labels come from ISO dates or session numbers.
export const teal = "#6fe4d3";
export const blue = "#a290ff";
const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
export const usd = (n) =>
  n == null
    ? "—"
    : "$" +
      n.toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: Math.abs(n) > 0 && Math.abs(n) < 1 ? 5 : 2,
      });
export const pct = (n) => (n == null ? "—" : number.format(n * 100) + "%");
export const sign = (n) => (n > 0 ? "+" : "");
export const zone = (n) => (n < 0 ? "negative" : "positive");

export function plot(
  container,
  labels,
  series,
  format,
  description,
  bands = [],
  height = 275,
) {
  // Rebuild on width changes, including when displaying a previously hidden tab.
  container._observer?.disconnect();
  const render = () => {
    const width = container.clientWidth;
    if (width < 150) return;
    const h = width < 440 ? 210 : height;
    const vals = series.flatMap((s) => s.data);
    let min = Math.min(...vals),
      max = Math.max(...vals);
    const pad = (max - min) * 0.09 || Math.max(0.001, Math.abs(max) * 0.025);
    min = format === usd ? Math.max(0, min - pad) : min - pad;
    max += pad;
    const left = Math.max(
      50,
      ...[min, max].map((v) => format(v).length * 7 + 5),
    );
    const right = width - 12,
      bottom = h - 30;
    const n = labels.length;
    const x = (i) => left + (right - left) * (n === 1 ? 0.5 : i / (n - 1));
    const y = (v) => 10 + ((bottom - 10) * (max - v)) / (max - min);
    const path = (s) =>
      s.data.map((v, i) => x(i).toFixed(2) + "," + y(v).toFixed(2));
    let content = "";
    for (let i = 0; i <= 4; i++) {
      const value = min + ((max - min) * i) / 4;
      content +=
        '<path stroke="#293650" d="M' +
        left +
        " " +
        y(value) +
        "H" +
        right +
        '"/><text x="0" y="' +
        (y(value) + 4) +
        '">' +
        format(value) +
        "</text>";
    }
    const ticks = Math.min(n, width < 475 ? 2 : 5);
    for (let i = 0; i < ticks; i++) {
      const k = ticks === 1 ? 0 : Math.round(((n - 1) * i) / (ticks - 1));
      const anchor = i === 0 ? "start" : i === ticks - 1 ? "end" : "middle";
      content +=
        '<text x="' +
        x(k) +
        '" y="' +
        (h - 5) +
        '" text-anchor="' +
        anchor +
        '">' +
        labels[k] +
        "</text>";
    }
    if (min < 0 && max > 0)
      content +=
        '<path stroke="#657394" d="M' + left + " " + y(0) + "H" + right + '"/>';
    for (const [lo, hi, fill] of bands) {
      content +=
        '<polygon fill="' +
        fill +
        '" points="' +
        path(series[lo]).concat(path(series[hi]).reverse()).join(" ") +
        '"/>';
    }
    if (series.length === 1 && n > 1)
      content +=
        '<polygon points="' +
        left +
        "," +
        bottom +
        " " +
        path(series[0]).join(" ") +
        " " +
        right +
        "," +
        bottom +
        '" fill="#6fe4d31c"/>';
    for (const s of series) {
      if (!s.color) continue;
      content +=
        '<polyline points="' +
        path(s).join(" ") +
        '" stroke-width="2" stroke="' +
        s.color +
        '" stroke-linejoin="round" fill="none"/>';
      content +=
        '<circle cx="' +
        x(n - 1) +
        '" cy="' +
        y(s.data.at(-1)) +
        '" r="3.5" fill="' +
        s.color +
        '"/>';
    }
    container.classList.add("plot");
    container.innerHTML =
      '<svg role="img" width="100%" height="' +
      h +
      '" fill="#adbad4" font-size="11">' +
      content +
      '<line visibility="hidden" y1="10" y2="' +
      bottom +
      '" stroke="#a8b9e2" stroke-dasharray="4 4"/></svg><output hidden></output>';
    const svg = container.querySelector("svg"),
      tip = container.querySelector("output"),
      cursor = svg.querySelector("line");
    svg.setAttribute("aria-label", description);
    svg.onpointermove = (e) => {
      const offset = e.clientX - svg.getBoundingClientRect().left;
      const k = Math.min(
        n - 1,
        Math.max(0, Math.round(((offset - left) / (right - left)) * (n - 1))),
      );
      tip.textContent = [
        labels[k],
        ...series.map((s) => s.label + "  " + format(s.data[k])),
      ].join("\n");
      tip.hidden = false;
      tip.style.left =
        Math.max(
          0,
          Math.min(
            width - tip.offsetWidth,
            x(k) > width / 2 ? x(k) - tip.offsetWidth - 10 : x(k) + 10,
          ),
        ) + "px";
      cursor.setAttribute("x1", x(k));
      cursor.setAttribute("x2", x(k));
      cursor.setAttribute("visibility", "visible");
    };
    svg.onpointerleave = () => {
      tip.hidden = true;
      cursor.setAttribute("visibility", "hidden");
    };
  };
  let previous = 0;
  container._observer = new ResizeObserver(() => {
    if (container.clientWidth !== previous) {
      previous = container.clientWidth;
      render();
    }
  });
  container._observer.observe(container);
  render();
}

export function metrics(rows) {
  return (
    '<div class="metrics">' +
    rows
      .map(
        ([label, value]) =>
          "<div><small>" + label + "</small><b>" + value + "</b></div>",
      )
      .join("") +
    "</div>"
  );
}
export function table(headers, rows, picked) {
  return (
    '<div class="scroll"><table><thead><tr>' +
    headers.map((h) => "<th>" + h + "</th>").join("") +
    "</tr></thead><tbody>" +
    rows
      .map(
        (row) =>
          '<tr class="' +
          (row[0] === picked ? "picked" : "") +
          '">' +
          row.map((v) => "<td>" + v + "</td>").join("") +
          "</tr>",
      )
      .join("") +
    "</tbody></table></div>"
  );
}
