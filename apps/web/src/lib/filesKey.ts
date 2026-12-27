import type { QueryClient } from "@tanstack/react-query";

/** Refresh every list that shows a file's note count, uploaded and synced. */
export function invalidateFileLists(qc: QueryClient, projectId: string) {
  qc.invalidateQueries({ queryKey: ["projects", projectId, "files"] });
  qc.invalidateQueries({
    queryKey: ["projects", projectId, "connected-sources"],
    // Not the list of sources or the folder picker, which asks Google.
    predicate: (query) => query.queryKey[4] === "items",
  });
}
