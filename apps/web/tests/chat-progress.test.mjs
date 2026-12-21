import assert from "node:assert/strict";
import test from "node:test";
import { chatActivityRows, chatProgressLabel, groupActionResults } from "../src/lib/chat-progress.ts";

const item = (name, summary = null, id = name) => ({
  id, name, summary, arguments: { query: "A private question that must not be repeated", file_id: "internal-id" },
});

test("progress follows the current operation and answer stream", () => {
  const events = [];
  assert.equal(chatProgressLabel(events, false), "Preparing answer");
  events.push(item("search"));
  assert.equal(chatProgressLabel(events, false), "Searching files");
  events[0].summary = "7 results for a private question";
  assert.equal(chatProgressLabel(events, false), "Preparing answer");
  events.push(item("get_file_chunks"));
  assert.equal(chatProgressLabel(events, false), "Reading sources");
  events[1].summary = "7 chunks";
  assert.equal(chatProgressLabel(events, true), "Writing answer");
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
    assert.equal(chatProgressLabel([item(name)], false), "Preparing answer");
  }
});
test("file and folder discovery remain separate actual actions", () => {
  const rows = chatActivityRows([item("list_files", "3 files"), item("list_folders", "2 folders")], false);
  assert.deepEqual(rows.map((row) => row.label), ["Found files", "Found folders"]);
});
test("thinking status follows provider summaries until answer text starts", () => {
  const thought = { ...item("thought", "Reasoning text"), thoughtComplete: false };
  assert.equal(chatProgressLabel([item("search", "7 results"), thought], false), "Thinking");
  assert.equal(chatProgressLabel([thought], true), "Writing answer");
  assert.equal(chatProgressLabel([{...thought, thoughtComplete:true}], false), "Preparing answer");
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
