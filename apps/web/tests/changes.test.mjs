import assert from "node:assert/strict";
import test from "node:test";
import {
  changeAction,
  changeActor,
  changeReason,
  groupAction,
  groupChanges,
  groupTarget,
  shortAction,
  unappliedSuggestion,
  decision,
} from "../src/lib/changes.ts";

const change = (values = {}) => ({
  number: 1,
  filename: "notes.md",
  action: "edited",
  via: "web",
  actor_user_id: "alex",
  actor_name: "Alex",
  client_name: null,
  details: {},
  created_at: "2026-01-01T00:00:00Z",
  ...values,
});

test("a change through an agent names the person who controls it", () => {
  assert.equal(changeActor(change()), "Alex");
  assert.equal(changeActor(change({ via: "agent", client_name: "Claude Code" })), "Alex");
});
test("missing names are not guessed", () => {
  assert.equal(changeActor(change({ actor_name: null })), "Unnamed member");
  assert.equal(
    changeActor(change({ via: "sync", client_name: "Google Drive", actor_name: null })),
    "Google Drive sync",
  );
});
test("renames and moves name both ends", () => {
  assert.equal(
    changeAction(change({ action: "renamed", details: { from: "a.md", to: "b.md" } })),
    "renamed a.md to b.md",
  );
  assert.equal(
    changeAction(change({ action: "moved", details: { from: "/", to: "/Specs/Old/" } })),
    "moved notes.md to Specs/Old",
  );
  assert.equal(
    changeAction(change({ action: "moved", details: { from: "/Specs/", to: "/" } })),
    "moved notes.md to the top level",
  );
});
test("files changed together become one entry, edits stay separate", () => {
  const at = (second) => `2026-01-01T00:00:${String(second).padStart(2, "0")}Z`;
  const groups = groupChanges([
    change({ number: 8, file_id: "a", action: "deleted", created_at: at(40) }),
    change({ number: 7, file_id: "b", action: "deleted", created_at: at(39) }),
    change({ number: 6, file_id: "c", action: "deleted", actor_user_id: "sam" }),
    change({ number: 5, file_id: "d", created_at: at(20) }),
    change({ number: 4, file_id: "e", created_at: at(20) }),
    change({ number: 3, file_id: "f", action: "uploaded", created_at: at(10) }),
    change({ number: 2, file_id: "g", action: "baseline", via: "unknown" }),
    change({ number: 1, file_id: "h", action: "uploaded", created_at: "2025-12-31T23:00:00Z" }),
  ]);
  assert.deepEqual(groups.map(groupAction), [
    "deleted 2 files",
    "deleted notes.md",
    "edited notes.md",
    "edited notes.md",
    "uploaded notes.md",
    "uploaded notes.md",
  ]);
  assert.equal(groupTarget(groups[0]), "2 files");
  assert.deepEqual(groups[0].filenames, ["notes.md", "notes.md"]);
  assert.equal(`${groupTarget(groups[1])} ${shortAction(groups[1].change)}`, "notes.md deleted");
});
test("an applied suggestion has one reason, a dismissal keeps only its own", () => {
  const proposal = { reason: null, proposal_title: "Update price", proposal_rationale: "New quote" };
  const applied = change({ action: "suggestion_applied", ...proposal });
  assert.equal(changeReason(applied), "New quote");
  assert.equal(changeReason({ ...applied, reason: "Agreed" }), "Agreed");
  assert.equal(changeReason({ ...applied, proposal_rationale: null }), "Update price");
  assert.equal(unappliedSuggestion(applied), null);
  const dismissed = { ...applied, action: "suggestion_dismissed" };
  assert.equal(changeReason(dismissed), null);
  assert.equal(unappliedSuggestion(dismissed), "Update price");
});

test("a file an agent created reads as created, not uploaded", () => {
  const created = change({ action: "created", via: "agent" });
  assert.equal(changeAction(created), "created notes.md");
  assert.equal(shortAction(created), "created");
});

test("a suggestion added as a note counts as accepted", () => {
  const noted = change({
    action: "suggestion_noted",
    filename: "contract.pdf",
    reason: null,
    proposal_title: "Extend the notice period",
    proposal_rationale: "Signed on 3 May.",
  });
  assert.equal(decision(noted), "Added as note");
  assert.equal(changeReason(noted), "Signed on 3 May.");
  assert.equal(changeAction(noted), "added a note to contract.pdf");
});

test("a note removed with an old version says why", () => {
  const removed = change({ action: "note_removed", filename: "a.pdf", details: { title: "x" } });
  assert.equal(changeAction(removed), "removed a note from a.pdf");
  removed.details.file_changed = true;
  assert.equal(changeAction(removed), "removed a note from a.pdf because the file changed");
});
