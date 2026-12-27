import assert from "node:assert/strict";
import test from "node:test";
import { checkFor, highlightQuote, isCitationCode, markQuote, numberedClusters, plainExcerpt, readableDates, splitCitationText, uniqueCitationRefs, withoutCitations } from "../src/lib/citations.ts";

const citations = [
  { file_id: "orion", page_no: 1, chunk_id: "owner" },
  { file_id: "orion", page_no: 2, chunk_id: "incident" },
  { file_id: "orion", page_no: 2, chunk_id: "retention" },
  { file_id: "orion", page_no: 1, chunk_id: "owner" },
];

test("preserves distinct passages from the same file and page with original indices", () => {
  assert.deepEqual(uniqueCitationRefs([2, 1, 3], citations), [2, 1, 3]);
});
test("collapses repeated chunks while retaining the first clickable index", () => {
  assert.deepEqual(uniqueCitationRefs([4, 1, 2, 2], citations), [4, 2]);
});
test("ignores out-of-range and non-integer references", () => {
  assert.deepEqual(uniqueCitationRefs([0, -1, 5, NaN, 1.5, 2], citations), [2]);
});

test("citation clusters keep the text around them", () => {
  assert.deepEqual(splitCitationText("Starts in May [1], then June [2][3]. Done"), [
    "Starts in May ",
    { refs: [1], text: "[1]" },
    ", then June ",
    { refs: [2, 3], text: "[2][3]" },
    ". Done",
  ]);
  assert.deepEqual(splitCitationText("A [1] [2, 4] b"), [
    "A ",
    { refs: [1, 2, 4], text: "[1] [2, 4]" },
    " b",
  ]);
  assert.deepEqual(splitCitationText("No markers [x] or []"), ["No markers [x] or []"]);
});

test("markers alone in inline code are citations, real code is not", () => {
  for (const text of ["[1]", "[1][3]", "[1, 2]", " [4] "]) assert.equal(isCitationCode(text, 4), true, text);
  for (const text of ["items[1]", "[1] + x", "[5]", "[0]", "[]", ""]) assert.equal(isCitationCode(text, 4), false, text);
});

test("numbered clusters match the API: in order, skipping code, links kept", () => {
  const text = numberedClusters("May [1]. Sam [2], set [1][3].\n```\nitems[1]\n```\nUses `rows[2]`. [2] See [4](x) and [1]");
  const clusters = splitCitationText(text).filter((part) => typeof part === "object");
  assert.deepEqual(
    clusters.filter((c) => c.marker !== undefined).map((c) => [c.marker, c.refs]),
    [[0, [1]], [1, [2]], [2, [1, 3]], [3, [2]], [5, [1]]],
  );
  assert.ok(text.includes("[4](x)"));
  assert.ok(text.includes("`rows[2]`"));
  assert.equal(splitCitationText(text).map((p) => (typeof p === "string" ? p : p.text)).join(""), text.replace(/[\u2061-\u2063]/g, ""));
});

test("a badge finds the check of its own claim", () => {
  const citation = { checks: [{ marker: 0, supported: true, quote: "a" }, { marker: 2, supported: false, quote: null }] };
  assert.equal(checkFor(citation, 2).supported, false);
  assert.equal(checkFor(citation, 1), undefined);
  assert.equal(checkFor(citation, undefined), undefined);
  assert.equal(checkFor({ checks: null }, 0), undefined);
});

test("a quote is marked across formatting, and the brackets never show", () => {
  const passage = "Intro. **Budget:** 640 EUR.\nNext";
  const marked = markQuote(passage, "**Budget:** 640 EUR.");
  assert.equal(marked, "Intro. \u2983**Budget:** 640 EUR.\u2984\nNext");
  assert.equal(markQuote(passage, "not there"), passage);
  assert.equal(markQuote(passage, null), passage);

  const text = (value) => ({ type: "text", value });
  const el = (tagName, children, properties = {}) => ({ type: "element", tagName, properties, children });
  const tree = { type: "root", children: [el("p", [
    text("Intro. \u2983"), el("strong", [text("Budget:")]), text(" 640 EUR."),
    el("a", [text("x.y\u2984")], { href: "https://x.y%E2%A6%84" }), text(" Next"),
  ])] };
  highlightQuote()(tree);
  const mark = (value) => el("mark", [text(value)]);
  assert.deepEqual(tree.children[0].children, [
    text("Intro. "), el("strong", [mark("Budget:")]), mark(" 640 EUR."),
    el("a", [mark("x.y")], { href: "https://x.y" }), text(" Next"),
  ]);
});

test("an answer is copied without its source numbers", () => {
  const copy = (text) => withoutCitations(text, 2);
  assert.equal(copy("It costs 70 USD [1]. Tax is extra [1][2], see `[2]`."), "It costs 70 USD. Tax is extra, see.");
  assert.equal(copy("- **Yes** [1, 2]\n- No"), "- **Yes**\n- No");
  // Text, a link and code that only look like source numbers.
  for (const text of ["Room [9] is free", "See [1](https://example.com)", "Use `items[1]`", "```\na [1]\n```"]) {
    assert.equal(copy(text), text);
  }
});

test("a small preview shows Markdown as plain lines", () => {
  const text = "## Prices\n\n| Plan | Price |\n| - | - |\n| Team | 20 USD |\n\n- **Tax:** not included";
  assert.equal(plainExcerpt(text), "Prices\nPlan · Price\nTeam · 20 USD\n- Tax: not included");
});

test("file dates are written for people", () => {
  assert.equal(readableDates("dated 2026-12, valid from 2027-02-01"), "Dated December 2026, valid from 1 February 2027");
  assert.equal(readableDates("dated 2026"), "Dated 2026");
});
