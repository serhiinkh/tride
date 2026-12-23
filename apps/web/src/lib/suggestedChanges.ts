import type { SuggestedUpdateRef, ToolEvent } from "@/lib/api";

/** The changes an answer shows as cards, each once. Those it prepared come first. */
export function suggestedChanges(events: ToolEvent[]): SuggestedUpdateRef[] {
  const prepared = events.flatMap(({ result }) => (result?.proposal ? [result.proposal] : []));
  const lookedUp = events.flatMap(({ result }) => result?.suggestions ?? []);
  const byId = new Map<string, SuggestedUpdateRef>();
  for (const change of [...prepared, ...lookedUp]) {
    if (!byId.has(change.suggested_update_id)) byId.set(change.suggested_update_id, change);
  }
  return [...byId.values()];
}
