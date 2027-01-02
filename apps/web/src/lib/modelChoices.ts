import type { ModelOption, RoleChoice } from "./api";

/** The menu entry for the model from the server settings. */
export const SERVER = "server";

const providers: Record<string, string> = { gemini: "Gemini", openai: "OpenAI", ollama: "Ollama", custom: "Your own server" };

export function optionName({ model, provider }: ModelOption): string {
  return provider === null ? "Off" : `${model} (${providers[provider] ?? provider})`;
}

/** Without the default, which has its own entry, unless an admin chose the same model. */
export function otherOptions({ chosen, server_setting: server, options }: RoleChoice): ModelOption[] {
  return options.filter((option) => option.value !== server.value || option.value === chosen);
}

/** What is wrong with the saved choice, if anything. */
export function choiceProblem({ chosen, problem, server_setting: server }: RoleChoice): string | null {
  if (!problem) return null;
  const reason = problem === "no_key" ? "has no key in the server settings" : "is not known to this version";
  return `${chosen} ${reason}, so Tride uses the server default: ${optionName(server)}.`;
}
