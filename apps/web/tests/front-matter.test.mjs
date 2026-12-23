import assert from "node:assert/strict";
import test from "node:test";
import { readSettings, splitFrontMatter, writeSettings } from "../src/lib/frontMatter.ts";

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

test("edits settings without touching the lines around them", () => {
  const block = "--- \ntitle: A\ntags: [x]\n---\n\n";
  assert.equal(readSettings(block), "title: A\ntags: [x]");
  assert.equal(writeSettings(block, readSettings(block)), block);
  assert.equal(writeSettings(block, "\ntitle: B\n\n"), "--- \ntitle: B\n---\n\n");
  assert.equal(writeSettings("---\na: 1\n---", "a: 2"), "---\na: 2\n---");
});

test("keeps Windows line ends in edited settings", () => {
  const block = "---\r\na: 1\r\nb: 2\r\n---\r\n";
  assert.equal(readSettings(block), "a: 1\nb: 2");
  assert.equal(writeSettings(block, "a: 1\nb: 3"), "---\r\na: 1\r\nb: 3\r\n---\r\n");
});

test("removes the block when all settings are cleared", () => {
  assert.equal(writeSettings("---\na: 1\n---\n\n", " \n"), "");
});
