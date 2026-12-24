import assert from "node:assert/strict";
import { assess, outcome, withNews } from "../stocklens/static/decision.js";
const now = Date.parse("2026-12-22T16:00:00Z");
const data = {
  as_of: "2026-12-21",
  quality: { contiguous_rows: 210 },
  history: Array.from({ length: 210 }, (_, i) => [null, i < 100 ? 80 : 100]),
};
const facts = {
  high: 150,
  low: 70,
  eps: 4,
  forward: 19,
  pe: 22,
  as_of: data.as_of,
  today: "2026-12-22",
  revenue_growth: 10,
  eps_growth: 8,
  quarters: ["2026-10-28", "2026-07-29", "2026-04-29", "2026-01-28"].map(
    (date) => ({ date, actual: 2, estimate: 1 }),
  ),
};
const signal = (changes = {}, price = 100) =>
  assess(data, { ...facts, ...changes }, price, now);
assert.equal(signal().verdict, "Buy");
assert.equal(signal({ high: 101 }).verdict, "Wait");
assert.equal(signal({ forward: null }).verdict, "Wait");
assert.equal(signal({ quarters: [] }).verdict, "Wait");
assert.equal(signal({ earnings_date: "2026-12-26" }).verdict, "Wait");
assert.equal(signal({ eps: -1 }).verdict, "No Buy");
assert.equal(signal({ revenue_growth: -4, eps_growth: -2 }).verdict, "No Buy");
assert.equal(signal({}, 120).verdict, "Wait");
assert.equal(signal({}, 60).verdict, "No Buy");
assert.deepEqual(signal({}, 60).range, [100, 100]);
assert.equal(outcome({ actual: -1, estimate: -2 }), "Beat");
assert.equal(outcome({ actual: 1, estimate: null }), "Unknown");
assert.equal(outcome({ actual: 0, estimate: 0 }), "Met");
assert.equal(assess(data, facts, 100, now + 864000000).verdict, "Wait");
const adverse = { available: true, pause: true },
  quiet = { available: true, pause: false };
for (const news of [
  { company: adverse, market: quiet },
  { company: quiet, market: adverse },
]) {
  assert.equal(withNews(signal(), news).verdict, "Wait");
  assert.deepEqual(withNews(signal(), news).range, signal().range);
  assert.equal(withNews(signal({ eps: -1 }), news).verdict, "No Buy");
}
assert.equal(
  withNews(signal(), { company: quiet, market: quiet }).verdict,
  "Buy",
);
assert.equal(withNews(signal(), { loading: true }).verdict, "Wait");
assert.equal(withNews(signal(), {}).verdict, "Buy");

const { withLearning } = await import("../stocklens/static/decision.js");
const screen = { verdict: "Buy", reasons: [], concerns: [], range: [98, 101] };
const flag = { days: 7, status: "active", pause: true };
for (const profiles of [
  [[flag], undefined],
  [undefined, [flag]],
]) {
  const adjusted = withLearning(screen, ...profiles);
  assert.equal(adjusted.verdict, "Wait");
  assert.deepEqual(adjusted.range, screen.range);
}
for (const verdict of ["Wait", "No Buy"])
  assert.equal(withLearning({ ...screen, verdict }, [flag]).verdict, verdict);
for (const p of [
  null,
  { ...flag, days: 30 },
  { ...flag, status: "collecting" },
  { ...flag, pause: false },
])
  assert.equal(withLearning(screen, [p]), screen);
