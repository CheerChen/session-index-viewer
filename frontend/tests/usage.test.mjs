import assert from "node:assert/strict";
import test from "node:test";
import {
  cacheHitRate, contextChipModel, contextSize, contextStatus, latestContext, usageChipModel, usageCopyText,
} from "../src/utils/usage.ts";

test("cache rate includes writes and distinguishes zero hits from absent input", () => {
  assert.equal(cacheHitRate({ input_tokens: 100, cache_read_tokens: 800, cache_creation_tokens: 100 }), 80);
  assert.equal(cacheHitRate({ input_tokens: 200, cache_read_tokens: 800 }), 80);
  assert.equal(cacheHitRate({ cache_creation_tokens: 100 }), 0);
  assert.equal(cacheHitRate({}), null);
});

test("context peak and last observed occupancy are separate", () => {
  const usage = { peak_context_tokens: 78_000, latest_context: { tokens: 73_000, window: 272_000 } };
  assert.equal(contextSize(usage), 78_000);
  assert.deepEqual(latestContext(usage), { tokens: 73_000, window: 272_000, percent: 26.8, fromConfig: false });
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

const ready = {
  peak_context_tokens: 400_000,
  latest_context: { tokens: 147_500, window: 500_000, window_source: "pi_config" },
  context_pending: false,
  compactions: { total: 2, auto: null },
  latest_cache: { percent: 99.3, before_compaction: false },
};

test("ready: occupancy, compaction total and latest cache, in that order", () => {
  const status = contextStatus(ready);
  assert.deepEqual(status.context, { tokens: 147_500, window: 500_000, percent: 29.5, fromConfig: true });
  assert.deepEqual(status.compactions, [{ label: "Compactions", value: "2" }]);
  assert.deepEqual(status.cache, { label: "Latest cache reuse", value: "99.3%" });
  assert.deepEqual(contextChipModel(ready, "pi"), {
    percent: 29.5, text: "29.5%", label: "Context status: 29.5% of 500k",
  });
  assert.match(usageCopyText({ source: "pi", usage: ready }), /context in use: 29\.5% \/ 500k \(window from current Pi config\)/);
});

test("pending after compaction shows no percentage and marks the cache as pre-compaction", () => {
  const usage = { ...ready, latest_context: null, context_pending: true,
    latest_cache: { percent: 99.3, before_compaction: true } };
  const status = contextStatus(usage);
  assert.equal(status.context, null);
  assert.equal(status.tokens, null);
  assert.match(status.unknownNote, /after compaction/);
  assert.equal(status.cache.label, "Cache reuse before compaction");
  assert.equal(contextChipModel(usage, "pi").percent, null);
  assert.equal(contextChipModel(usage, "pi").text, "Compacted");
});

test("unknown window keeps the measured size; no compaction record means no compaction row", () => {
  const usage = { ...ready, latest_context: { tokens: 147_500, window: null, window_source: null },
    compactions: null, latest_cache: null };
  const status = contextStatus(usage);
  assert.equal(status.context, null);
  assert.equal(status.tokens, 147_500);
  assert.equal(status.unknownNote, "Context window not recorded.");
  assert.deepEqual(status.compactions, []);
  assert.deepEqual(status.cache, { label: "Latest cache reuse", value: "Not recorded" });
  assert.equal(contextChipModel(usage, "claude").text, "147.5k");
});

test("known triggers split automatic and manual compactions", () => {
  assert.deepEqual(contextStatus({ ...ready, compactions: { total: 3, auto: 2 } }).compactions, [
    { label: "Auto-compactions", value: "2" },
    { label: "Manual compactions", value: "1" },
  ]);
});
