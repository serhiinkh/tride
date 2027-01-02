import assert from "node:assert/strict";
import test from "node:test";

import { choiceProblem, optionName, otherOptions } from "../src/lib/modelChoices.ts";

const luna = { value: "openai/gpt-6-luna", model: "gpt-6-luna", provider: "openai" };

test("a model is shown with its provider", () => {
  assert.equal(optionName(luna), "gpt-6-luna (OpenAI)");
  assert.equal(optionName({ value: "off", model: "off", provider: null }), "Off");
});

test("a choice that cannot be used says what Tride uses instead", () => {
  const choice = { role: "base", chosen: "gemini/gemini-helium", problem: null, server_setting: luna, options: [] };
  assert.equal(choiceProblem(choice), null);
  assert.match(choiceProblem({ ...choice, problem: "no_key" }), /no key in the server settings.*gpt-6-luna \(OpenAI\)/);
  assert.match(choiceProblem({ ...choice, problem: "unknown" }), /not known to this version/);
});

test("the default is not in the menu twice", () => {
  const sol = { value: "openai/gpt-6.2-sol", model: "gpt-6.2-sol", provider: "openai" };
  const choice = { role: "base", chosen: null, problem: null, server_setting: luna, options: [luna, sol] };
  assert.deepEqual(otherOptions(choice), [sol]);
  assert.deepEqual(otherOptions({ ...choice, chosen: luna.value }), [luna, sol]);
});
