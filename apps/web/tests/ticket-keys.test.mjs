import assert from "node:assert/strict";
import test from "node:test";
import { linkTickets, MAX_TICKET_KEYS, ticketKeys } from "../src/lib/ticketKeys.ts";

const text = (value) => ({ type: "text", value });
const element = (tagName, ...children) => ({ type: "element", tagName, properties: {}, children });
const run = (...children) => {
  const tree = { type: "root", children };
  linkTickets(new Map([["SHOP-1", "/t/one"]]))(tree);
  return tree.children;
};
const plain = (nodes) => nodes.map((node) => (node.type === "text" ? node.value : `<${node.tagName} ${node.properties.href ?? ""}>${plain(node.children)}`)).join("");

test("keys are found once, but not in addresses, branches or longer names", () => {
  assert.deepEqual(ticketKeys(["SHOP-2, SHOP-1 and SHOP-2", "(A2_B-7)"]), ["A2_B-7", "SHOP-1", "SHOP-2"]);
  assert.deepEqual(ticketKeys(["x.com/browse/SHOP-1 fix/SHOP-1 SHOP-1-fix shop-1 mySHOP-1 SHOP-1a A-1"]), []);
});
test("a long chat asks for its newest keys", () => {
  const keys = ticketKeys(Array.from({ length: 150 }, (_, n) => `SHOP-${n + 1000}`));
  assert.equal(keys.length, MAX_TICKET_KEYS);
  assert.equal(keys.at(-1), "SHOP-1149");
});
test("only known tickets become links, and the text around them stays", () => {
  const [p] = run(element("p", text("Do SHOP-1[1], not SHOP-12 or UTF-8. "), element("strong", text("SHOP-1"))));
  assert.equal(plain(p.children), "Do <a /t/one>SHOP-1[1], not SHOP-12 or UTF-8. <strong ><a /t/one>SHOP-1");
});
test("code and other links stay as they are", () => {
  const before = [element("pre", element("code", text("SHOP-1"))), element("code", text("SHOP-1")), element("a", text("SHOP-1"))];
  assert.deepEqual(run(...structuredClone(before)), before);
});
