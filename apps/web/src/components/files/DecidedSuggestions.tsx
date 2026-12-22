import { useState } from "react";

import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import { Button } from "@/components/ui/button";
import type { useChanges } from "@/hooks/useChanges";
import type { ProjectChange } from "@/lib/api";
import { changeAction, changeActor, changeReason } from "@/lib/changes";
import { formatRelative } from "@/lib/utils";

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
      <ul className="scrollbar-thin flex max-h-[30rem] flex-col divide-y overflow-y-auto">
        {decided.changes.map((change) => {
          const proposer = change.proposed_by_name;
          const reason = changeReason(change);
          return (
            <li
              key={change.number}
              className="flex items-start justify-between gap-4 px-4 py-3 text-sm"
            >
              <div className="flex min-w-0 flex-col gap-1">
                <p className="break-words font-medium">{change.proposal_title}</p>
                <p className="break-words">
                  {changeActor(change)} {changeAction(change)}
                </p>
                <p className="break-words text-muted-foreground">
                  {reason ? `Reason: ${reason}` : "No reason given"}
                </p>
                <p className="text-xs text-muted-foreground">
                  {proposer && `Suggested by ${proposer} · `}
                  <time
                    dateTime={change.created_at}
                    title={new Date(change.created_at).toLocaleString()}
                  >
                    {formatRelative(change.created_at)}
                  </time>
                </p>
              </div>
              {change.has_content && (
                <Button
                  variant="outline"
                  size="sm"
                  className="h-8 shrink-0"
                  onClick={() => setOpened(change)}
                >
                  View change
                </Button>
              )}
            </li>
          );
        })}
        {decided.hasNextPage && (
          <li className="p-2">
            <Button
              variant="ghost"
              size="sm"
              className="w-full"
              disabled={decided.isFetchingNextPage}
              onClick={() => void decided.fetchNextPage()}
            >
              Show older decisions
            </Button>
          </li>
        )}
      </ul>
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
