import type { ModelState } from "./api";

const number = new Intl.NumberFormat("en-US");

export const MODEL_USE: Record<ModelState["kind"], string> = {
  generation: "Answers and summaries",
  embedding: "Search and new files",
  decision: "Quick decisions",
};

export const NO_RESIDENCY =
  "This model is a preview on Google Cloud. Google does not promise yet that requests stay in your region. The docs explain how to turn it off, under Network and Data Location.";

const MODEL_REASONS: Record<NonNullable<ModelState["reason"]>, string> = {
  access: "The provider refused access. Check the API key and its permissions.",
  limit: "The limit or the credit at the provider is used up.",
  not_found: "The provider does not know this model. Check the model name.",
  other: "The server log has the details.",
};

export function modelProblem({ failing, failures, reason }: ModelState): string | null {
  if (!failing) return null;
  return `The last ${number.format(failures)} requests failed. ${MODEL_REASONS[reason ?? "other"]}`;
}
