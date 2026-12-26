import assert from "node:assert/strict";
import { test } from "node:test";

import { decision, decisionReason } from "../src/lib/changes.ts";
import { changedText, chatQuestion, groupByFile, neighbourId } from "../src/lib/suggestionGroups.ts";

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

test("the chat question names the suggestion and asks for a new version only in a conflict", () => {
  const conflict = chatQuestion("Fix the date", "plan.md", true);
  assert.match(conflict, /"Fix the date" for plan\.md.*new version.*ask me first/);
  assert.doesNotMatch(chatQuestion("Fix the date", "plan.md", false), /new version/);
});
