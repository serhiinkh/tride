import assert from "node:assert/strict";
import test from "node:test";
import { api } from "../src/lib/api.ts";

function response(blocks) {
  return new Response(new ReadableStream({
    start(controller) {
      for (const block of blocks) controller.enqueue(new TextEncoder().encode(block));
      controller.close();
    },
  }), { headers: { "Content-Type": "text/event-stream" } });
}
const user = 'event: user\ndata: {"id":"question"}\n\n';
const assistant = 'event: assistant\ndata: {"id":"answer"}\n\n';

test("surfaces EOF before the terminal answer as a failure", async (t) => {
  t.mock.method(globalThis, "fetch", async () => response([user, 'event: token\ndata: {"text":"partial"}\n\n']));
  const events = [];
  await assert.rejects(async () => {
    for await (const event of api.chats.streamMessage("project", "chat", {content:"Question"})) events.push(event);
  }, /connection ended before the answer finished/);
  assert.deepEqual(events.map((event) => event.event), ["user", "token"]);
});
test("keeps the same request identity and Thinking mode over a retried stream", async (t) => {
  const inputs = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    inputs.push(JSON.parse(options.body));
    return response(inputs.length === 1
      ? [user, 'event: error\ndata: {"message":"failed"}\n\n']
      : [user.slice(0, 9), user.slice(9) + assistant]);
  });
  const request = { content:"Question", mode:"thinking", request_id:"same-request", replace_from_message_id:"edited-turn" };
  const attempts = [];
  for (let i=0; i<2; i++) {
    const events = [];
    for await (const event of api.chats.streamMessage("project", "chat", request)) events.push(event);
    attempts.push(events.map((event) => event.event));
  }
  assert.deepEqual(inputs, [request, request]);
  assert.deepEqual(attempts, [["user", "error"], ["user", "assistant"]]);
});
test("HTTP rejection fails before a provisional user turn is shown", async (t) => {
  t.mock.method(globalThis, "fetch", async () => new Response('{}', {status:503}));
  const events = [];
  await assert.rejects(async () => {
    for await (const event of api.chats.streamMessage("project", "chat", {content:"Question"})) events.push(event);
  }, /HTTP 503/);
  assert.deepEqual(events, []);
});

test("per-action source snapshots survive split SSE frames", async (t) => {
  const result = {items:[{
    kind:"passage", title:"Handbook.pdf", excerpt:"Enrollment closes on 11 March.", path:"/",
    source:{chunk_id:"chunk", file_id:"file", store_file_id:"attachment", filename:"Handbook.pdf",
      folder_path:"/", page_no:1, content:"Enrollment closes on 11 March at 17:00 UTC.", score:0.01},
    source_truncated:false,
  }], total:1};
  const frame = `event: tool_result\ndata: ${JSON.stringify({id:"search-1", name:"search", summary:"1 result", result})}\n\n`;
  t.mock.method(globalThis, "fetch", async () => response([frame.slice(0, 70), frame.slice(70), assistant]));
  const events = [];
  for await (const event of api.chats.streamMessage("project", "chat", {content:"Question"})) events.push(event);
  assert.deepEqual(events[0].data.result, result);
  assert.equal(events[0].data.id, "search-1");
});

test("a stopped partial answer is a saved terminal response, not a stream failure", async (t) => {
  const stopped = {id:"answer", role:"assistant", status:"stopped", content:"Partial answer"};
  t.mock.method(globalThis, "fetch", async () => response([user,
    'event: token\ndata: {"text":"Partial answer"}\n\n',
    `event: assistant\ndata: ${JSON.stringify(stopped)}\n\n`]));
  const events = [];
  for await (const event of api.chats.streamMessage("project", "chat", {content:"Question", request_id:"turn"})) events.push(event);
  assert.deepEqual(events.map((event) => event.event), ["user", "token", "assistant"]);
  assert.deepEqual(events.at(-1).data, stopped);
});

test("Stop targets the original request and chat with an independent POST", async (t) => {
  const calls = [];
  t.mock.method(globalThis, "fetch", async (url, options) => {
    calls.push({url, options});
    return new Response(null, {status:204});
  });
  await api.chats.stopGeneration("project", "saved-chat", "original-turn");
  assert.equal(calls[0].url, "/v1/projects/project/chats/saved-chat/requests/original-turn/stop");
  assert.equal(calls[0].options.method, "POST");
  assert.equal(calls[0].options.credentials, "include");
});
