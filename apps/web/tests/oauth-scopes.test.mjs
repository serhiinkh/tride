import assert from "node:assert/strict";
import test from "node:test";

import { accessChoices, readScopes } from "../src/lib/oauthScopes.ts";

test("reading is the first choice when an agent asks for more", () => {
  const scopes = ["search:read", "files:read", "files:write"];
  assert.deepEqual(accessChoices(scopes), ["read", "write"]);
  assert.deepEqual(readScopes(scopes), ["search:read", "files:read"]);
});

test("an agent that only reads cannot be given more", () => {
  assert.deepEqual(accessChoices(["search:read", "files:read"]), ["read"]);
});

test("an unknown permission counts as changing files", () => {
  assert.deepEqual(accessChoices(["search:read", "something:new"]), ["read", "write"]);
  assert.deepEqual(accessChoices(["something:new"]), ["write"]);
});
