import assert from "node:assert/strict";
import { test } from "node:test";

import { documentKindLabel, filePreview, isPlainTextFile, separateBlocks } from "../src/lib/filePreview.ts";
import { markQuote } from "../src/lib/citations.ts";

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

test("extracted lines stay separate, while lists, tables and code stay whole", () => {
  assert.equal(
    separateBlocks("Goals\nShip it.\n- one\n- two\n| a |\n| - |\n| 1 |\nRevenue"),
    "Goals\n\nShip it.\n\n- one\n- two\n\n| a |\n| - |\n| 1 |\n\nRevenue",
  );
  assert.equal(separateBlocks("a\n\nb"), "a\n\nb");
  assert.equal(separateBlocks("```\nx\ny\n```"), "```\nx\ny\n```");
});

test("a marked quote does not change how lines are separated", () => {
  const text = "Prices\n- Team: 20 USD\n- Enterprise: 70 USD";
  const separated = separateBlocks(markQuote(text, "- Enterprise: 70 USD"));
  assert.equal(separated.replace(/[\u2983\u2984]/g, ""), separateBlocks(text));
});
