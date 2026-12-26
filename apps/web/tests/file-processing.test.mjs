import assert from "node:assert/strict";
import { test } from "node:test";

import { processingFailureMessage } from "../src/lib/fileProcessing.ts";

test("a file without readable text gets its own message", () => {
  const message = processingFailureMessage(
    "No readable text was found in this file, so it will not appear in search.",
  );
  assert.match(message, /^No readable text/);
  assert.doesNotMatch(message, /Try again/);
});

test("an unknown failure keeps the general message", () => {
  assert.equal(processingFailureMessage("boom"), "This file could not be processed. Try again.");
});
