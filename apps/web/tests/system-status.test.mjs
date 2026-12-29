import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { queueSummary, taskLabel } from "../src/lib/systemStatus.ts";

const status = { waiting: 0, running: 0, longest_wait_seconds: 0 };

test("the summary says how long the oldest job waits", () => {
  assert.equal(queueSummary(status), "No jobs are waiting");
  assert.equal(queueSummary({ ...status, waiting: 1300, running: 1, longest_wait_seconds: 5 }), "1,300 waiting, 1 running");
  assert.equal(
    queueSummary({ ...status, waiting: 3, longest_wait_seconds: 185 }),
    "3 waiting, 0 running. The oldest has waited 3 minutes",
  );
});

test("every kind of job has a name people understand", () => {
  const handlers = readFileSync(
    new URL("../../../python-packages/engine/src/engine/ingestion/handlers.py", import.meta.url),
    "utf8",
  );
  const tasks = [...handlers.matchAll(/@register\("(\w+)"\)/g)].map((match) => match[1]);
  assert.ok(tasks.length > 5);
  for (const task of tasks) assert.notEqual(taskLabel(task), task);
});
