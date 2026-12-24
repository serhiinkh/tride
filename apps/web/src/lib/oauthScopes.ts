const READ_SCOPES = new Set(["search:read", "files:read"]);

/** What approving an agent allows, in words. A scope this page does not know
 *  counts as write access, so the text never promises less than it grants. */
export function describeAgentAccess(scopes: string[]): { summary: string; note: string | null } {
  if (scopes.every((scope) => READ_SCOPES.has(scope))) {
    return { summary: "read files and suggest updates in one Tride project", note: null };
  }
  return {
    summary: "read, create and change files in one Tride project",
    note: "Everyone in the project sees these files and changes. They are recorded under your name.",
  };
}
