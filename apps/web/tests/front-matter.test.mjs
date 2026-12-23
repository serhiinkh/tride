import assert from "node:assert/strict";
import test from "node:test";
import { splitFrontMatter } from "../src/lib/frontMatter.ts";

test("keeps the settings block and the blank lines after it apart", () => {
  assert.deepEqual(splitFrontMatter("---\ntitle: A\ntags: [x]\n---\n\n# Hi\n"), [
    "---\ntitle: A\ntags: [x]\n---\n\n",
    "# Hi\n",
  ]);
  assert.deepEqual(splitFrontMatter("---\r\na: 1\r\n---\r\nHi"), ["---\r\na: 1\r\n---\r\n", "Hi"]);
  assert.deepEqual(splitFrontMatter("---\na: 1\n---"), ["---\na: 1\n---", ""]);
});

test("leaves the indentation of the first line alone", () => {
  assert.deepEqual(splitFrontMatter("---\na: 1\n---\n\n    code\n"), [
    "---\na: 1\n---\n\n",
    "    code\n",
  ]);
});

test("does not mistake a rule for a settings block", () => {
  for (const text of ["---\n\nText\n\n---\n", "---\nText\n---\n", "# Hi\n\n---\na: 1\n---\n", ""]) {
    assert.deepEqual(splitFrontMatter(text), ["", text]);
  }
});
