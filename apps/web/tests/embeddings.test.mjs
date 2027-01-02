import assert from "node:assert/strict";
import test from "node:test";

import { prepareCost, prepareProgress } from "../src/lib/embeddings.ts";

test("the price is shown before anything is sent", () => {
  const status = { texts: 3000, ready: 1000, estimated_tokens: 6_000_000, estimated_cost_usd: "0.12" };
  assert.equal(prepareCost(status), "2,000 texts to prepare. About 6,000,000 tokens, about $0.12.");
  assert.match(prepareCost({ ...status, ready: 3000 }), /Nothing has to be sent/);
  assert.match(prepareCost({ ...status, estimated_cost_usd: "0.0004" }), /less than \$0\.01/);
  assert.match(prepareCost({ ...status, estimated_cost_usd: "0" }), /without a price/);
  assert.match(prepareCost({ ...status, estimated_cost_usd: null }), /does not know the price/);
});

test("progress has the time that is left once it is known", () => {
  const status = { ready: 1200, texts: 3000, seconds_left: null };
  assert.equal(prepareProgress(status), "1,200 of 3,000 texts ready. Other background jobs can come first.");
  assert.equal(prepareProgress({ ...status, seconds_left: 300 }), "1,200 of 3,000 texts ready, about 5 minutes left");
  assert.match(prepareProgress({ ...status, seconds_left: 20 }), /about 1 minute left/);
  assert.match(prepareProgress({ ...status, seconds_left: 9000 }), /about 3 hours left/);
});
