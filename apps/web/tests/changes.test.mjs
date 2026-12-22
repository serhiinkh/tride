import assert from "node:assert/strict";
import test from "node:test";
import {
  changeAction,
  changeActor,
  changeProposer,
  groupAction,
  groupChanges,
} from "../src/lib/changes.ts";

const change = (values = {}) => ({
  number: 1,
  filename: "notes.md",
  action: "edited",
  via: "web",
  actor_user_id: "alex",
  actor_name: "Alex",
  client_name: null,
  suggested_update_id: null,
  proposed_by_name: null,
  proposed_client_name: null,
  details: {},
  created_at: "2026-01-01T00:00:00Z",
  ...values,
});

test("an agent is never shown as the person whose access it used", () => {
  assert.equal(changeActor(change()), "Alex");
  assert.equal(
    changeActor(change({ via: "agent", client_name: "Claude Code" })),
    "Alex's Claude Code",
  );
  assert.equal(changeActor(change({ via: "agent" })), "Alex's agent");
  assert.equal(
    changeActor(change({ via: "agent", client_name: "Claude Code", actor_name: null })),
    "Claude Code",
  );
  assert.equal(
    changeActor(change({ via: "agent", actor_name: null })),
    "An agent",
  );
});
test("missing names are not guessed", () => {
  assert.equal(changeActor(change({ actor_name: null })), "Unnamed member");
  assert.equal(changeProposer(change({ suggested_update_id: "s" })), null);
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
});
