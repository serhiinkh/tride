import assert from "node:assert/strict";
import { test } from "node:test";

import { isEditableDirectUpload, readOnlyMessage } from "../src/lib/fileEditing.ts";

const file = (filename, source_type = "direct_upload", source_provider = null) => ({
  filename,
  source_type,
  source_provider,
});

test("uploaded Markdown and text files can be changed", () => {
  for (const name of ["plan.md", "NOTES.TXT"]) {
    assert.equal(isEditableDirectUpload(file(name)), true);
    assert.equal(readOnlyMessage(file(name)), null);
  }
});

test("a Google Drive file is read-only, also when it is Markdown", () => {
  const drive = file("plan.md", "connector", "google_drive");
  assert.equal(isEditableDirectUpload(drive), false);
  assert.match(readOnlyMessage(drive), /as a note, or change it in Google Drive/);
});

test("an uploaded PDF takes a note or a corrected version", () => {
  assert.match(readOnlyMessage(file("report.pdf")), /as a note, or upload a corrected version/);
});

test("nothing is claimed about a file that is not loaded", () => {
  assert.equal(readOnlyMessage(undefined), null);
});
