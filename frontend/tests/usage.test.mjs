import assert from "node:assert/strict";
import test from "node:test";
import { cacheHitRate, contextSize, latestContext, usageChipModel, usageCopyText } from "../src/utils/usage.ts";

test("cache rate includes writes and distinguishes zero hits from absent input", () => {
  assert.equal(cacheHitRate({ input_tokens: 100, cache_read_tokens: 800, cache_creation_tokens: 100 }), 80);
  assert.equal(cacheHitRate({ input_tokens: 200, cache_read_tokens: 800 }), 80);
  assert.equal(cacheHitRate({ cache_creation_tokens: 100 }), 0);
  assert.equal(cacheHitRate({}), null);
});

test("context peak and last observed occupancy are separate", () => {
  const usage = { peak_context_tokens: 78_000, latest_context: { tokens: 73_000, window: 272_000 } };
  assert.equal(contextSize(usage), 78_000);
  assert.deepEqual(latestContext(usage), { tokens: 73_000, window: 272_000, percent: 27 });
  assert.equal(contextSize({ input_tokens: 500_000 }), 0);
  assert.equal(latestContext({ peak_context_tokens: 78_000, model: "gpt-5.6-sol" }), null);
});

test("fork summaries show branch totals but do not invent totals for missing parents", () => {
  const usage = { peak_context_tokens: 1_000, input_tokens: 100, token_scope: "branch" };
  const chip = usageChipModel(usage, "pi");
  assert.match(chip.primary, /peak ctx/);
  assert.match(chip.secondary, /100 branch tokens/);
  const unknown = { source: "pi", usage: { ...usage, token_scope: "unknown", input_tokens: null } };
  assert.match(usageCopyText(unknown), /branch total: n\/a/);
  assert.match(usageCopyText(unknown), /cumulative cache hit rate: —/);
});
