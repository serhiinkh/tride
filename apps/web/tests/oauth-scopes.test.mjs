import assert from "node:assert/strict";
import test from "node:test";

import { describeAgentAccess } from "../src/lib/oauthScopes.ts";

test("read scopes are described without write access", () => {
  const access = describeAgentAccess(["search:read", "files:read"]);
  assert.equal(access.summary, "read files and suggest updates in one Tride project");
  assert.equal(access.note, null);
});

test("write and unknown scopes are described as changing files", () => {
  for (const scope of ["files:write", "something:new"]) {
    const access = describeAgentAccess(["search:read", scope]);
    assert.match(access.summary, /create and change files/);
    assert.match(access.note, /under your name/);
  }
});
