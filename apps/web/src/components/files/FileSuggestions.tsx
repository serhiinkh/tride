import { Link } from "react-router-dom";

import { Card } from "@/components/ui/card";
import { useSuggestedUpdates } from "@/hooks/useSuggestedUpdates";
import { formatRelative } from "@/lib/utils";

/** Suggested updates to this file that wait for a decision. */
export function FileSuggestions({ projectId, fileId }: { projectId: string; fileId: string }) {
  const open = useSuggestedUpdates(projectId, "open");
  const waiting = (open.data ?? []).filter((item) => item.target_file_id === fileId);
  if (waiting.length === 0) return null;
  return (
    <Card className="p-0 text-sm">
      <h2 className="px-4 pt-4 font-semibold">Suggestions</h2>
      <ul className="divide-y">
        {waiting.map((item) => (
          <li key={item.id} className="px-4 py-3 last:pb-4">
            <Link
              to={`/projects/${projectId}/suggestions/${item.id}`}
              className="break-words font-medium underline-offset-4 hover:underline"
            >
              {item.title}
            </Link>
            <p className="mt-1 text-xs text-muted-foreground">
              Suggested {formatRelative(item.created_at)}
            </p>
          </li>
        ))}
      </ul>
    </Card>
  );
}
