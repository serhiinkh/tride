import assert from "node:assert/strict";
import test from "node:test";

import { modelProblem } from "../src/lib/modelState.ts";

test("a failing model says what to check", () => {
  const model = { failing: true, failures: 24, reason: "limit" };
  assert.equal(modelProblem({ ...model, failing: false }), null);
  assert.equal(modelProblem(model), "The last 24 requests failed. The limit or the credit at the provider is used up.");
  assert.match(modelProblem({ ...model, reason: null }), /server log/);
});
