/** Every query of a project's change history. Invalidate it after a change. */
export const changesAllKey = (projectId: string) =>
  ["projects", projectId, "changes"] as const;
