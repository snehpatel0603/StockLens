import assert from "node:assert/strict";
import {
  evidenceFor,
  generate,
  parseBrief,
} from "../stocklens/static/brief.js";

const base = {
  symbol: "ABC",
  verdict: "Wait",
  positives: ["Improving growth."],
  concerns: ["Valuation is high."],
  facts: {
    today: "2026-01-01",
    earnings_date: "2026-01-09",
    email: "private@example.com",
  },
  news: {
    company: {
      available: true,
      positive: 1,
      negative: 0,
      highlights: [0, 1],
      items: [
        { title: "Other company", focused: false },
        {
          title: "Orders rise",
          focused: true,
          source: "Wire",
          link: "https://example.com/",
          tone: "Bullish",
        },
      ],
    },
  },
  forecast: null,
  filings: null,
};
const snapshot = evidenceFor(base);
assert.equal(snapshot.defaults[1].text, base.concerns[0]);
assert.match(snapshot.defaults[2].text, /2026-01-09/);
assert.equal(
  snapshot.evidence.some((row) => row.text === "Other company"),
  false,
);
assert.ok(snapshot.evidence.some((row) => row.text === "Orders rise"));
assert.doesNotThrow(() =>
  evidenceFor({ ...base, news: {}, facts: {}, positives: [], concerns: [] }),
);
const point = { text: "Growth is improving.", id: 1 };
const data = { summary: point, risk: point, watch: point };
assert.equal(parseBrief(JSON.stringify(data), 1).length, 3);
for (const risk of [
  { ...point, id: 5 },
  { ...point, id: 0 },
  { ...point, text: "Shares hit $500." },
  { ...point, text: "Buy now for guaranteed gains." },
  { ...point, text: "<script>bad()</script>" },
]) {
  assert.throws(() => parseBrief(JSON.stringify({ ...data, risk }), 1));
}
let destroyed = 0;
const fake = {
  create: async () => ({
    prompt: async (input, opts) => {
      assert.ok(
        !input.includes("private@example.com") && !input.includes("https://"),
      );
      assert.equal(JSON.parse(input).screen, "Wait");
      assert.ok(opts.responseConstraint);
      return JSON.stringify(data);
    },
    destroy() {
      destroyed++;
    },
  }),
};
const controller = new AbortController();
assert.equal(
  (await generate(fake, snapshot, controller.signal, () => {})).length,
  3,
);
controller.abort();
await assert.rejects(generate(fake, snapshot, controller.signal, () => {}));
assert.equal(destroyed, 2);
