// A current screening rule. Never use today's fundamentals in a historical backtest.
const mean = (xs) => xs.reduce((sum, x) => sum + x, 0) / xs.length;

export function outcome(row) {
  if (!Number.isFinite(row?.actual) || !Number.isFinite(row?.estimate))
    return "Unknown";
  return row.actual > row.estimate
    ? "Beat"
    : row.actual < row.estimate
      ? "Miss"
      : "Met";
}

export function assess(data, facts, price, now = Date.now()) {
  const f = facts || {},
    bars = data.history.slice(-data.quality.contiguous_rows).map((r) => r[1]);
  const positives = [],
    cautions = [],
    stops = [];
  let range = null;
  if (bars.length >= 21) {
    const last = bars.slice(-21);
    const changes = last.slice(1).map((x, i) => x / last[i] - 1);
    const avg = mean(changes),
      sigma = Math.sqrt(changes.reduce((a, x) => a + (x - avg) ** 2, 0) / 19);
    const center = mean(last.slice(1));
    range = [center / (1 + sigma / 2), center * (1 + sigma / 2)];
  }
  const dated =
    data.quality.stale_sessions ||
    data.retry_after ||
    now - Date.parse(data.as_of) > 7 * 86400000;
  if (dated)
    cautions.push("The closing history is out of date. Refresh the report.");
  if (bars.length < 200)
    cautions.push(
      "Fewer than 200 consecutive closes are available to check the trend.",
    );
  else if (
    price <= mean(bars.slice(-200)) ||
    mean(bars.slice(-50)) <= mean(bars.slice(-200))
  )
    stops.push("The price or its 50-day average is below the 200-day trend.");
  else
    positives.push(
      "Price and the 50-day average are above the long-term trend.",
    );
  if (!facts) cautions.push("Checking company results…");
  else {
    const results = (f.quarters || []).map(outcome);
    const misses = results.filter((r) => r === "Miss").length,
      beats = results.filter((r) => r === "Beat").length;
    if (!f.as_of || now - Date.parse(f.as_of) > 7 * 86400000)
      cautions.push("Recent company data is missing.");
    if (Number.isFinite(f.eps) && f.eps <= 0)
      stops.push(
        "The company did not earn a profit per share over the past year.",
      );
    if (f.revenue_growth < 0 && f.eps_growth < 0)
      stops.push("Revenue and earnings per share are both declining.");
    else if (f.revenue_growth > 0 && f.eps_growth > 0)
      positives.push("Revenue and earnings per share grew year over year.");
    else cautions.push("Growth in both revenue and earnings is unconfirmed.");
    if (misses >= 3 && now - Date.parse(f.quarters[0].date) <= 150 * 86400000)
      stops.push(
        "Earnings missed estimates in at least three of the last four quarters.",
      );
    else if (
      results.length !== 4 ||
      results.includes("Unknown") ||
      now - Date.parse(f.quarters[0].date) > 150 * 86400000
    )
      cautions.push("Four recent earnings comparisons are unavailable.");
    else if (beats < 2 || misses > 1)
      cautions.push("Recent earnings have been inconsistent.");
    else
      positives.push(
        "The company beat estimates in " + beats + " of four quarters.",
      );
    if (!(f.pe > 0 && f.forward > 0))
      cautions.push(
        "A positive trailing and forward P/E could not be verified.",
      );
    else if (f.forward > 30 || f.forward > f.pe * 1.1)
      cautions.push(
        "Forward P/E is above 30 or more than 10% above trailing P/E.",
      );
    else positives.push("Forward P/E meets the valuation limit.");
    if (
      f.earnings_date &&
      f.earnings_date >= f.today &&
      Date.parse(f.earnings_date) - Date.parse(f.today) <= 7 * 86400000
    )
      cautions.push(
        "Earnings are due within a week. Recheck after the report.",
      );
    if (f.high > 0 && price >= f.high * 0.98)
      cautions.push("Price is within 2% of the 52-week high or above it.");
    if (f.low > 0 && price <= f.low * 1.02)
      cautions.push(
        "The price is close to or below its 52-week low. Check for further declines.",
      );
    if (!(f.high > 0 && f.low > 0))
      cautions.push("The 52-week range is unavailable.");
  }
  if (range && price > range[1])
    cautions.push("Price is above the buying range. Wait for a pullback.");
  else if (range && price < range[0])
    cautions.push(
      "Price has fallen below the range. Wait for it to stabilize.",
    );
  const verdict =
    dated || !facts
      ? "Wait"
      : stops.length
        ? "No Buy"
        : cautions.length
          ? "Wait"
          : "Buy";
  return {
    verdict,
    range,
    positives,
    concerns: [...stops, ...cautions],
    reasons: [...stops, ...cautions, ...positives],
  };
}

// Sentiment is a downside check only. Never change the price range.
export function withNews(base, news) {
  if (!news) return base;
  const pauses = [];
  if (news.company?.available && news.company.pause) pauses.push("company");
  if (news.market?.available && news.market.pause) pauses.push("market");
  const partial = !news.company?.available || !news.market?.available;
  if (news.loading)
    return {
      ...base,
      verdict: base.verdict === "Buy" ? "Wait" : base.verdict,
      impact: "Checking recent headlines…",
    };
  if (!pauses.length)
    return {
      ...base,
      impact: partial
        ? "News coverage incomplete · No news adjustment."
        : "No change from news · Financial checks determine the result.",
    };
  const reason =
    "Negative " + pauses.join(" and ") + " news warrants a closer look.";
  if (base.verdict === "Buy")
    return {
      ...base,
      verdict: "Wait",
      reasons: [reason, ...base.reasons],
      impact: "News changed Buy to Wait. Review the headlines below.",
    };
  return {
    ...base,
    impact:
      reason + " The financial checks already indicate " + base.verdict + ".",
  };
}

export function withLearning(base, ml, ai) {
  if (base.verdict !== "Buy") return base;
  const warning = (rows) =>
    rows?.some((p) => p?.days === 7 && p.status === "active" && p.pause);
  const name = warning(ml) ? "ML" : warning(ai) ? "AI news" : null;
  if (!name) return base;
  const reason =
    "The adjusted 7-day " +
    name +
    " forecast points to a loss with less than a 50% chance of a gain.";
  return {
    ...base,
    verdict: "Wait",
    impact: "The learned " + name + " adjustment changed Buy to Wait.",
    concerns: [reason, ...base.concerns],
    reasons: [reason, ...base.reasons],
  };
}

// A business can be profitable and growing even when the entry screen says wait.
export function business(f, now = Date.now()) {
  if (!f) return "Checking…";
  const age = now - Date.parse(f.as_of);
  const quarters = f.quarters ?? [];
  const latest = now - Date.parse(quarters[0]?.date);
  if (
    !(age >= 0 && age <= 7 * 86400000) ||
    ![f.eps, f.revenue_growth, f.eps_growth].every(Number.isFinite) ||
    quarters.length !== 4 ||
    !(latest >= 0 && latest <= 150 * 86400000) ||
    quarters.some((q) => outcome(q) === "Unknown")
  )
    return "Limited data";
  const beats = quarters.filter((q) => outcome(q) === "Beat").length;
  const misses = quarters.filter((q) => outcome(q) === "Miss").length;
  if (f.eps <= 0 || (f.revenue_growth < 0 && f.eps_growth < 0) || misses >= 3)
    return "Weak";
  return f.revenue_growth > 0 && f.eps_growth > 0 && beats >= 2 && misses <= 1
    ? "Strong"
    : "Mixed";
}

export function entryToday(data, price, range, verdict, now = Date.now()) {
  if (
    !range ||
    data.quality.stale_sessions ||
    data.retry_after ||
    now - Date.parse(data.as_of) > 7 * 86400000
  )
    return "Unclear";
  if (verdict === "Buy") return "Favorable";
  if (verdict === "No Buy") return "Avoid";
  if (price > range[1]) return "Wait · above range";
  if (price < range[0]) return "Wait · below range";
  return "Wait · in range";
}

export function peerScreen(f, candidates, now = Date.now()) {
  const eligible = (x) =>
    x &&
    x.industry &&
    x.industry === f.industry &&
    x.source &&
    x.source === f.source &&
    x.forward > 0 &&
    Number.isFinite(x.forward) &&
    business(x, now) !== "Limited data" &&
    Math.abs(Date.parse(x.as_of) - Date.parse(f.as_of)) <= 3 * 86400000;
  if (!eligible(f)) return { count: 0 };
  const comparisons = [];
  let count = 0;
  for (const p of candidates) {
    const meta = f.peers?.find((m) => m.symbol === p?.symbol);
    if (!meta || p.symbol === f.symbol || !eligible(p)) continue;
    count++;
    if (
      business(p, now) !== "Strong" ||
      p.forward > 30 ||
      !(p.pe > 0) ||
      p.forward > p.pe * 1.1
    )
      continue;
    const edges = [];
    if (p.revenue_growth - f.revenue_growth >= 1)
      edges.push("faster sales growth");
    if (p.eps_growth - f.eps_growth >= 1) edges.push("faster EPS growth");
    if (p.forward <= f.forward * 0.95) edges.push("lower forward P/E");
    if (edges.length >= 2) comparisons.push({ p, meta, edges });
  }
  return {
    count,
    pick: comparisons.sort(
      (a, b) => b.edges.length - a.edges.length || a.p.forward - b.p.forward,
    )[0],
  };
}
