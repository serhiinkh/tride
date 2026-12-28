const READ_SCOPES = new Set(["search:read", "files:read"]);

export type AgentAccess = "read" | "write";

/** The part of the requested permissions that only reads. */
export function readScopes(scopes: string[]): string[] {
  return scopes.filter((scope) => READ_SCOPES.has(scope));
}

/** What a person can choose. A scope this page does not know counts as write access, so
 *  the text never promises less than it grants. */
export function accessChoices(scopes: string[]): AgentAccess[] {
  const read = readScopes(scopes);
  if (read.length === scopes.length) return ["read"];
  return read.length > 0 ? ["read", "write"] : ["write"];
}

export const ACCESS_TEXT: Record<AgentAccess, { label: string; description: string }> = {
  read: {
    label: "Read only",
    description: "Search and read files, and suggest updates that a person reviews.",
  },
  write: {
    label: "Read and change files",
    description:
      "Also create and change files. Everyone in the project sees this, recorded under your name.",
  },
};
