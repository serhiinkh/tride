import assert from "node:assert/strict";
import test from "node:test";
import { uniqueCitationRefs } from "../src/lib/citations.ts";

const citations = [
  { file_id: "orion", page_no: 1, chunk_id: "owner" },
  { file_id: "orion", page_no: 2, chunk_id: "incident" },
  { file_id: "orion", page_no: 2, chunk_id: "retention" },
  { file_id: "orion", page_no: 1, chunk_id: "owner" },
];

test("preserves distinct passages from the same file and page with original indices", () => {
  assert.deepEqual(uniqueCitationRefs([2, 1, 3], citations), [2, 1, 3]);
});
test("collapses repeated chunks while retaining the first clickable index", () => {
  assert.deepEqual(uniqueCitationRefs([4, 1, 2, 2], citations), [4, 2]);
});
test("ignores out-of-range and non-integer references", () => {
  assert.deepEqual(uniqueCitationRefs([0, -1, 5, NaN, 1.5, 2], citations), [2]);
});
