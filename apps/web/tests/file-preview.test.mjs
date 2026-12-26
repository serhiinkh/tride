import assert from "node:assert/strict";
import { test } from "node:test";

import { documentKindLabel, filePreview, isPlainTextFile } from "../src/lib/filePreview.ts";

test("only PDFs and images reach the browser as files", () => {
  assert.deepEqual(filePreview("Price list.PDF"), { kind: "pdf", mimeType: "application/pdf" });
  assert.deepEqual(filePreview("photo.jpeg"), { kind: "image", mimeType: "image/jpeg" });
  // A page could contain scripts, also under a misleading name.
  for (const name of ["page.html", "page.htm", "a.pdf.html", "a.svg", "b.docx", "c.xlsx", "pdf"]) {
    assert.deepEqual(filePreview(name), { kind: "text" }, name);
  }
});

test("HTML is never treated as formatted text", () => {
  assert.equal(isPlainTextFile("page.HTML"), true);
  assert.equal(isPlainTextFile("report.docx"), false);
});

test("a document kind reads like words", () => {
  assert.equal(documentKindLabel("meeting_notes"), "Meeting notes");
  for (const kind of ["unknown", null, undefined, ""]) assert.equal(documentKindLabel(kind), null);
});
