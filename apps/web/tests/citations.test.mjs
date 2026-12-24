import assert from "node:assert/strict";
import test from "node:test";
import { isCitationCode, splitCitationText, uniqueCitationRefs } from "../src/lib/citations.ts";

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

test("citation clusters keep the text around them", () => {
  assert.deepEqual(splitCitationText("Starts in May [1], then June [2][3]. Done"), [
    "Starts in May ",
    { refs: [1], text: "[1]" },
    ", then June ",
    { refs: [2, 3], text: "[2][3]" },
    ". Done",
  ]);
  assert.deepEqual(splitCitationText("A [1] [2, 4] b"), [
    "A ",
    { refs: [1, 2, 4], text: "[1] [2, 4]" },
    " b",
  ]);
  assert.deepEqual(splitCitationText("No markers [x] or []"), ["No markers [x] or []"]);
});

test("markers alone in inline code are citations, real code is not", () => {
  for (const text of ["[1]", "[1][3]", "[1, 2]", " [4] "]) assert.equal(isCitationCode(text, 4), true, text);
  for (const text of ["items[1]", "[1] + x", "[5]", "[0]", "[]", ""]) assert.equal(isCitationCode(text, 4), false, text);
});
