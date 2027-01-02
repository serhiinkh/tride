import type { EmbeddingStatus } from "./api";

const number = new Intl.NumberFormat("en-US");

export const textCount = (count: number) => `${number.format(count)} ${count === 1 ? "text" : "texts"}`;

/** What is missing, and what it costs to prepare it. */
export function prepareCost({ texts, ready, estimated_cost_usd: cost, estimated_tokens: tokens }: EmbeddingStatus): string {
  if (ready === texts) return "All texts are ready from before. Nothing has to be sent.";
  const size = `${textCount(texts - ready)} to prepare. About ${number.format(tokens ?? 0)} tokens`;
  if (cost === null) return `${size}. Tride does not know the price of this model.`;
  const amount = Number(cost);
  if (amount === 0) return `${size}, without a price per token.`;
  return `${size}, ${amount < 0.01 ? "less than $0.01" : `about $${amount.toFixed(2)}`}.`;
}

export const readyCount = ({ ready, texts }: EmbeddingStatus) => `${number.format(ready)} of ${textCount(texts)} ready`;

export function prepareProgress(status: EmbeddingStatus): string {
  const done = readyCount(status);
  const left = status.seconds_left;
  if (left === null) return `${done}. Other background jobs can come first.`;
  const minutes = Math.ceil(left / 60);
  if (minutes < 120) return `${done}, about ${minutes} ${minutes === 1 ? "minute" : "minutes"} left`;
  return `${done}, about ${Math.round(minutes / 60)} hours left`;
}
