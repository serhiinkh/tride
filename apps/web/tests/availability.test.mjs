import assert from "node:assert/strict";
import test from "node:test";

import { ApiError, availability } from "../src/lib/api.ts";

test("only an answer without a database covers the app", () => {
  new ApiError(500, null);
  new ApiError(503, { detail: "Google Drive is not reachable" });
  new ApiError(503, null);
  assert.equal(availability.get(), false);

  const changes = [];
  const stop = availability.subscribe(() => changes.push(availability.get()));
  const error = new ApiError(503, { code: "tride_unavailable", detail: "Try again later." });
  new ApiError(503, { code: "tride_unavailable" });
  assert.equal(error.unavailable, true);
  availability.set(false);
  stop();
  assert.deepEqual(changes, [true, false]);
});
