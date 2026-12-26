import { useState } from "react";
import { Link } from "react-router-dom";

import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { useChanges } from "@/hooks/useChanges";
import type { ProjectChange } from "@/lib/api";
import { changeActor, decision, decisionReason, isAccepted } from "@/lib/changes";
import { formatRelative } from "@/lib/utils";

const HEAD = "px-4 py-2 text-left font-medium";
const CELL = "px-4 py-3 align-top";

/** Suggestions that were applied or dismissed, with who decided and why. */
export function DecidedSuggestions({
  projectId,
  decided,
}: {
  projectId: string;
  decided: ReturnType<typeof useChanges>;
}) {
  const [opened, setOpened] = useState<ProjectChange | null>(null);

  if (decided.isError || decided.changes.length === 0) {
    return (
      <p className="px-4 py-10 text-center text-sm text-muted-foreground">
        {decided.isError ? "Could not load decided suggestions" : "No decisions recorded yet"}
      </p>
    );
  }

  return (
    <>
      <table className="w-full text-sm">
        <thead className="border-b bg-muted/20 text-xs text-muted-foreground">
          <tr>
            <th scope="col" className={`${HEAD} hidden w-36 sm:table-cell`}>Decision</th>
            <th scope="col" className={HEAD}>Suggestion</th>
            <th scope="col" className={`${HEAD} hidden w-1/3 lg:table-cell`}>Reason</th>
            <th scope="col" className={`${HEAD} hidden w-40 sm:table-cell`}>Decided by</th>
            <th scope="col" className="w-20"><span className="sr-only">Change</span></th>
          </tr>
        </thead>
        <tbody className="divide-y">
          {decided.changes.map((change) => {
            const reason = decisionReason(change);
            const person = changeActor(change);
            const badge = (
              <Badge
                variant={isAccepted(change) ? "success" : "secondary"}
                className="whitespace-nowrap"
              >
                {decision(change)}
              </Badge>
            );
            const when = (
              <time
                dateTime={change.created_at}
                title={new Date(change.created_at).toLocaleString()}
              >
                {formatRelative(change.created_at)}
              </time>
            );
            return (
              <tr key={change.number}>
                <td className={`${CELL} hidden sm:table-cell`}>{badge}</td>
                <td className={CELL}>
                  <div className="mb-1 sm:hidden">{badge}</div>
                  <p className="break-words font-medium">{change.proposal_title}</p>
                  <Link
                    to={`/projects/${projectId}/files/${change.file_id}`}
                    className="break-all text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
                  >
                    {change.filename}
                  </Link>
                  {reason && <p className="mt-1 break-words lg:hidden">{reason}</p>}
                  <p className="mt-1 text-xs text-muted-foreground sm:hidden">
                    {person} · {when}
                  </p>
                </td>
                <td className={`${CELL} hidden break-words lg:table-cell`}>
                  {reason ?? <span className="text-muted-foreground">No reason given</span>}
                </td>
                <td className={`${CELL} hidden sm:table-cell`}>
                  <p className="break-words">{person}</p>
                  <p className="text-xs text-muted-foreground">{when}</p>
                  {change.proposed_by_name && change.proposed_by_name !== person && (
                    <p className="text-xs text-muted-foreground">
                      Suggested by {change.proposed_by_name}
                    </p>
                  )}
                </td>
                <td className="px-4 py-2 text-right align-top">
                  {change.has_content && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-8"
                      aria-label={`View change: ${change.proposal_title}`}
                      onClick={() => setOpened(change)}
                    >
                      View
                    </Button>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {decided.hasNextPage && (
        <div className="border-t p-2">
          <Button
            variant="ghost"
            size="sm"
            className="w-full"
            disabled={decided.isFetchingNextPage}
            onClick={() => void decided.fetchNextPage()}
          >
            Show older decisions
          </Button>
        </div>
      )}
      {opened && (
        <FileHistoryDialog
          projectId={projectId}
          fileId={opened.file_id}
          filename={opened.filename}
          initialChange={opened}
          onClose={() => setOpened(null)}
        />
      )}
    </>
  );
}
