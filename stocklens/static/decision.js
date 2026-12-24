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
