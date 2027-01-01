import assert from "node:assert/strict";
import test from "node:test";
import { chatActivityRows, chatActivitySummary, chatProgressLabel, groupActionResults } from "../src/lib/chat-progress.ts";

const item = (name, summary = null, id = name) => ({
  id, name, summary, arguments: { query: "A private question that must not be repeated", file_id: "internal-id" },
});

test("status names the current step and keeps it until the next one starts", () => {
  const events = [];
  assert.equal(chatProgressLabel(events), "Thinking");
  events.push(item("search"));
  assert.equal(chatProgressLabel(events), "Searching files");
  events[0].summary = "7 results for a private question";
  assert.equal(chatProgressLabel(events), "Searching files");
  events.push(item("get_file_chunks"));
  assert.equal(chatProgressLabel(events), "Reading sources");
  events.push(item("search", "4 results", "search-2"));
  assert.equal(chatProgressLabel(events), "Reading sources");
});
test("finished heading says what was done, counting each source once", () => {
  const read = (id, file_id) => ({ ...item("get_file_chunks", "7 chunks", id), arguments: { file_id } });
  assert.deepEqual(chatActivitySummary([item("search", "7 results")]), { label: "Searched files", more: 0 });
  assert.deepEqual(
    chatActivitySummary([item("search", "7 results"), read("a", "one"), read("b", "two"), read("c", "one")]),
    { label: "Searched files, read 2 sources", more: 0 },
  );
});
test("finished heading names up to five actions and counts the rest", () => {
  const names = ["search", "list_files", "read_file", "list_suggested_updates", "propose_edit", "propose_file"];
  const all = names.map((name) => item(name, "done"));
  const five = "Searched files, looked through the file list, read 1 source, checked suggested updates, prepared a change";
  assert.deepEqual(chatActivitySummary(all.slice(0, 5)), { label: five, more: 0 });
  assert.deepEqual(chatActivitySummary(all), { label: five, more: 1 });
});
test("finished heading never names a failed or unfinished step", () => {
  const label = (...items) => chatActivitySummary(items).label;
  assert.equal(label(item("search", "error: private details"), item("get_file_chunks")), "Steps did not finish");
  assert.equal(label(item("search", "2 results"), item("propose_edit", "error: x")), "Searched files");
  assert.equal(label(item("internal_future_tool", "private output")), "Finished");
  assert.equal(label(item("thought", "Reasoning text")), "Thought through the question");
});
test("each actual action retains its identity and execution order, including repeats", () => {
  const events = [item("search", "7 results", "search-1"), item("get_file_chunks", "30 chunks", "read-1"),
    item("search", "4 results", "search-2"), item("get_file_chunks", "2 chunks", "read-2")];
  const rows = chatActivityRows(events, false);
  assert.deepEqual(rows.map(({id, label}) => ({id, label})), [
    {id:"search-1", label:"Searched files"}, {id:"read-1", label:"Read source"},
    {id:"search-2", label:"Searched files"}, {id:"read-2", label:"Read source"},
  ]);
  assert(rows.every((row) => row.status === "completed"));
});
test("only reported actions appear, with no synthetic stages for a simple question", () => {
  assert.deepEqual(chatActivityRows([], false), []);
  const rows = chatActivityRows([item("search", "7 results")], false);
  assert.equal(rows.length, 1);
  assert.equal(rows[0].label, "Searched files");
});
test("read actions nest a filename only when it is available from matching citations", () => {
  const event = item("get_file_chunks", "7 chunks");
  assert.equal(chatActivityRows([event], false)[0].filename, undefined);
  assert.equal(chatActivityRows([event], false, [{file_id:"other-id", filename:"Wrong.pdf"}])[0].filename, undefined);
  assert.equal(chatActivityRows([event], false, [{file_id:"internal-id", filename:"Handbook.pdf"}])[0].filename, "Handbook.pdf");
});
test("failed and unfinished actions are never presented as successful", () => {
  const rows = chatActivityRows([item("search", "error: private provider details"), item("get_file_chunks")], false);
  assert.deepEqual(rows.map(({label, status}) => ({label, status})), [
    {label:"Search failed", status:"failed"}, {label:"Action not completed", status:"incomplete"},
  ]);
  assert.equal(chatActivityRows([item("search")], true)[0].status, "running");
});
test("unknown tools use generic labels without exposing internal names, queries, or results", () => {
  for (const name of ["internal_future_tool", "constructor", "__proto__"]) {
    const rows = chatActivityRows([item(name, "private output")], false);
    assert.equal(rows[0].label, "Finished action");
    assert.equal(JSON.stringify(rows).includes("private"), false);
    assert.equal(chatProgressLabel([item(name)]), "Thinking");
  }
});
test("file and folder discovery remain separate actual actions", () => {
  const rows = chatActivityRows([item("list_files", "3 files"), item("list_folders", "2 folders")], false);
  assert.deepEqual(rows.map((row) => row.label), ["Found files", "Found folders"]);
});
test("thinking status follows provider summaries", () => {
  const thought = { ...item("thought", "Reasoning text"), thoughtComplete: false };
  assert.equal(chatProgressLabel([item("search", "7 results"), thought]), "Thinking");
  assert.equal(chatProgressLabel([{...thought, thoughtComplete:true}]), "Thinking");
  assert.equal(chatActivityRows([thought], true)[0].status, "running");
  const finished = chatActivityRows([{...thought, thoughtComplete:true}], false)[0];
  assert.equal(finished.status, "completed");
  assert.equal(finished.thought, "Reasoning text");
});

test("result snapshots stay attached to their own action, including empty results", () => {
  const result = {total:1, items:[{
    kind:"passage", title:"Handbook.pdf", excerpt:"A short excerpt", path:"/",
    source:{chunk_id:"chunk-one", file_id:"file-one", content:"Full saved passage"},
    source_truncated:false,
  }]};
  const empty = {total:0, items:[]};
  const rows = chatActivityRows([
    {...item("search", "1 result", "first"), result},
    {...item("search", "0 results", "second"), result:empty},
  ], false);
  assert.deepEqual(rows[0].result, result);
  assert.deepEqual(rows[1].result, empty);
});
test("legacy filename metadata never becomes an invented action result", () => {
  const row = chatActivityRows([item("get_file_chunks", "7 chunks")], false,
    [{file_id:"internal-id", filename:"Known name.pdf"}])[0];
  assert.equal(row.filename, "Known name.pdf");
  assert.equal(row.result, undefined);
});


test("passages group by file identity in first-hit order without losing source snapshots", () => {
  const passage = (fileId, chunkId, title = "Handbook.pdf") => ({kind:"passage", title, excerpt:chunkId,
    source:{file_id:fileId, chunk_id:chunkId, filename:title, page_no:2, content:chunkId}, source_truncated:false});
  const first = passage("one", "a");
  const otherFile = passage("two", "b");
  const second = passage("one", "c");
  const input = [first, otherFile, second];
  const groups = groupActionResults(input);
  assert.deepEqual(groups.map((group) => group.key), ["file:one", "file:two"]);
  assert.deepEqual(groups[0].passages, [first, second]);
  assert.equal(groups[0].passages[1], second);
  assert.deepEqual(groups[1].passages, [otherFile]);
  assert.equal(input.length, 3);
  assert.equal(groupActionResults([otherFile])[0].passages.length, 1);
});

test("file metadata, folders, and missing-source results never become invented passage groups", () => {
  const items = [{kind:"file", title:"Handbook.pdf"}, {kind:"folder", title:"Policies"},
    {kind:"passage", title:"Legacy result", source:null}];
  const groups = groupActionResults(items);
  assert(groups.every((group) => group.kind === "item"));
  assert.deepEqual(groups.map((group) => group.item), items);
  assert.deepEqual(groupActionResults([]), []);
});

test("tickets are named as tickets and grouped apart from files", () => {
  const read = { ...item("read_ticket", "read SHOP-1"), arguments: { ticket: "SHOP-1" } };
  assert.equal(chatProgressLabel([item("search_tickets")]), "Searching tickets");
  assert.equal(
    chatActivitySummary([item("search_tickets", "2 tickets"), read, { ...read, id: "again" }]).label,
    "Searched tickets, read 1 source",
  );
  const part = (ticketId, fileId, chunkId) => ({kind:"passage", title:chunkId, excerpt:"", path:"/",
    source:{ticket_id:ticketId, file_id:fileId, chunk_id:chunkId, filename:chunkId, content:"x"}, source_truncated:false});
  const groups = groupActionResults([part("t1", null, "a"), part("t2", null, "b"), part("t1", null, "c"), part(null, "f", "d")]);
  assert.deepEqual(groups.map((group) => group.passages.length), [2, 1, 1]);
});
