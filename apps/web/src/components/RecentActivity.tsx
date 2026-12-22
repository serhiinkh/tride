import { useEffect, useState } from "react";

import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useChanges } from "@/hooks/useChanges";
import type { ProjectChange } from "@/lib/api";
import { changeActor, groupAction, groupChanges } from "@/lib/changes";
import { formatRelative } from "@/lib/utils";

const STEP = 6;
// A large sync can fill whole pages with one entry. Keep looking for more, but
// only this many pages per step.
const PAGES_PER_STEP = 3;

/** The latest changes across all of a project's files, including deleted ones. */
export function RecentActivity({ projectId }: { projectId: string }) {
  const history = useChanges(projectId);
  const [visible, setVisible] = useState(STEP);
  const [opened, setOpened] = useState<ProjectChange | null>(null);
  const groups = groupChanges(history.changes);
  const hasMore = groups.length > visible || history.hasNextPage;

  const pages = history.data?.pages.length ?? 0;
  const { hasNextPage, isFetching, fetchNextPage } = history;
  const wantsMore =
    groups.length < visible && pages < (visible / STEP) * PAGES_PER_STEP;

  useEffect(() => {
    if (wantsMore && hasNextPage && !isFetching) void fetchNextPage();
  }, [wantsMore, hasNextPage, isFetching, fetchNextPage]);

  return (
    <Card className="p-4">
      <h2 className="text-sm font-semibold tracking-tight">Recent activity</h2>
      <p className="mt-1 text-xs text-muted-foreground">
        Who changed files and decided on suggestions
      </p>
      {history.isLoading ? (
        <div className="mt-4 h-44 animate-pulse rounded-md bg-muted/30" />
      ) : history.isError ? (
        <div className="mt-4 flex flex-col items-start gap-2" role="alert">
          <p className="text-sm text-muted-foreground">Could not load recent activity.</p>
          <Button variant="outline" size="sm" onClick={() => void history.refetch()}>
            Try again
          </Button>
        </div>
      ) : groups.length === 0 ? (
        <div className="mt-4 flex h-44 items-center justify-center rounded-md border border-dashed bg-muted/10 px-4 text-center text-sm text-muted-foreground">
          No activity recorded yet
        </div>
      ) : (
        <>
          <ul className="mt-3 flex flex-col divide-y">
            {groups.slice(0, visible).map((group) => {
              const { change, count } = group;
              const canOpen = count === 1 && change.has_content;
              const text = (
                <>
                  <span className="font-medium">{changeActor(change)}</span>{" "}
                  {groupAction(group)}
                </>
              );
              return (
                <li key={change.number} className="flex flex-col gap-0.5 py-2 text-sm">
                  <div className="flex items-baseline justify-between gap-3">
                    {canOpen ? (
                      <button
                        type="button"
                        className="min-w-0 break-words text-left underline-offset-4 hover:underline"
                        onClick={() => setOpened(change)}
                      >
                        {text}
                      </button>
                    ) : (
                      <span className="min-w-0 break-words">{text}</span>
                    )}
                    <time
                      dateTime={change.created_at}
                      title={new Date(change.created_at).toLocaleString()}
                      className="shrink-0 text-xs text-muted-foreground"
                    >
                      {formatRelative(change.created_at)}
                    </time>
                  </div>
                  {change.reason && (
                    <p className="line-clamp-2 break-words text-xs text-muted-foreground">
                      {change.reason}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
          {hasMore && (
            <Button
              variant="ghost"
              size="sm"
              className="mt-2 w-full"
              disabled={history.isFetchingNextPage}
              onClick={() => setVisible((count) => count + STEP)}
            >
              Show more
            </Button>
          )}
        </>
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
    </Card>
  );
}
