import { Link } from "react-router-dom";

import { useSuggestedUpdates } from "@/hooks/useSuggestedUpdates";

/** Shows that a file has suggestions waiting, and opens the first one. The row around it
 *  may select or drag, so the link keeps its own clicks and keys. */
export function FileSuggestionsLink({
  projectId,
  fileId,
}: {
  projectId: string;
  fileId: string;
}) {
  const open = useSuggestedUpdates(projectId, "open");
  const waiting = (open.data ?? []).filter((item) => item.target_file_id === fileId);
  if (waiting.length === 0) return null;
  return (
    <Link
      to={`/projects/${projectId}/suggestions/${waiting[0].id}`}
      draggable={false}
      className={"shrink-0 text-xs font-medium underline-offset-4 hover:underline"}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => event.stopPropagation()}
    >
      {waiting.length} {waiting.length === 1 ? "suggestion" : "suggestions"}
    </Link>
  );
}
