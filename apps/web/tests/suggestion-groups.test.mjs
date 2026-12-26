import assert from "node:assert/strict";
import { test } from "node:test";

import { decision, decisionReason } from "../src/lib/changes.ts";
import { changedLines, changedText, chatQuestion, groupByFile, neighbourId } from "../src/lib/suggestionGroups.ts";

const item = (id, target_file_id, created_at) => ({ id, target_file_id, created_at });
const files = [
  { id: "a", filename: "plan.md", folder_display_path: "/" },
  { id: "b", filename: "api.md", folder_display_path: "/Engineering/" },
];

test("suggestions are grouped by file, oldest first", () => {
  const groups = groupByFile(
    [item("3", "a", "2026-03"), item("2", "b", "2026-02"), item("1", "a", "2026-01")],
    files,
  );
  assert.deepEqual(
    groups.map((group) => [group.folder, group.filename, group.items.map(({ id }) => id)]),
    [["", "plan.md", ["1", "3"]], ["Engineering", "api.md", ["2"]]],
  );
});

test("after a decision the next suggestion is shown, else the one before", () => {
  const ordered = [item("1"), item("2"), item("3")];
  assert.equal(neighbourId(ordered, "1"), "2");
  assert.equal(neighbourId(ordered, "3"), "2");
  assert.equal(neighbourId([item("1")], "1"), null);
  assert.equal(neighbourId(ordered, "missing"), null);
});

test("a decision never borrows the suggestion's reason for a dismissal", () => {
  const change = { reason: null, proposal_title: "Fix", proposal_rationale: "New quote" };
  const applied = { ...change, action: "suggestion_applied" };
  const dismissed = { ...change, action: "suggestion_dismissed" };
  assert.deepEqual([decision(applied), decisionReason(applied)], ["Applied", "New quote"]);
  assert.deepEqual([decision(dismissed), decisionReason(dismissed)], ["Dismissed", null]);
  assert.equal(decisionReason({ ...applied, reason: "Agreed" }), "Agreed");
});

test("the suggested text has no diff marks or removed lines", () => {
  const patch =
    "--- a/x\n+++ b/x\n@@ -1,3 +1,4 @@\n # Plan\n-March\n+May\n+2027\n end\n@@ -9 +10 @@\n-a\n+b\n\\ No newline at end of file\n";
  assert.equal(changedText(patch, "new"), "May\n2027\n\nb");
  assert.equal(changedText("@@ -1 +0,0 @@\n-gone\n", "new"), "");
  assert.equal(changedText(null, "new"), "");
  assert.equal(changedText(patch, "old"), "March\n\na");
});

const suggestion = {
  title: "Fix the date",
  patch: "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-March\n+June\n",
  reason: "Sam said so.",
};

test("the chat question of a conflict quotes both texts and the reason", () => {
  const message = chatQuestion(suggestion, "plan.md", {
    state: "conflict",
    before: "# Plan\n\nMay\n\nend\n",
    after: "# Plan\n\nJune\n\nend\n",
    sha256: "x",
  });
  assert.match(message, /"Fix the date" for plan\.md/);
  assert.match(message, /In the file now:\n> May\n\nSuggested:\n> June\n\nReason given:\n> Sam said so\./);
  assert.match(message, /prepare a new version.*ask me first/);
});

test("the chat question never shows old text as the current one", () => {
  const unsaved = { state: "conflict", before: null, after: null, sha256: null };
  assert.doesNotMatch(chatQuestion(suggestion, "plan.md", unsaved), /In the file now|Text to replace|March/);
  const readOnly = chatQuestion(suggestion, "plan.md", { ...unsaved, state: "read_only" });
  assert.match(readOnly, /Text to replace:\n> March/);
  assert.doesNotMatch(readOnly, /new version/);
});

test("long texts are shortened in the chat question", () => {
  const long = { ...suggestion, reason: "x".repeat(20_000) };
  assert.ok(chatQuestion(long, "plan.md", undefined).length < 1_500);
});

test("changed lines leave out what both texts share", () => {
  assert.deepEqual(changedLines("a\nb\nc", "a\nb\nb\nc"), { before: "", after: "b" });
  assert.deepEqual(changedLines("same", "same"), { before: "", after: "" });
});
