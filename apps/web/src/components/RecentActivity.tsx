import { useEffect, useState } from "react";

import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useChanges } from "@/hooks/useChanges";
import type { ProjectChange } from "@/lib/api";
import {
  changeActor,
  groupAction,
  groupChanges,
  groupTarget,
  shortAction,
  type ChangeGroup,
} from "@/lib/changes";
import { formatRelative } from "@/lib/utils";

const STEP = 6;
// A large sync can fill whole pages with one entry. Keep looking for more, but
// only this many pages per step.
const PAGES_PER_STEP = 3;
const MAX_FILENAMES = 8;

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
        What happened to the files in this project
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
          <TooltipProvider delayDuration={200} disableHoverableContent>
            <ul className="mt-3 flex flex-col divide-y">
              {groups.slice(0, visible).map((group) => (
                <li key={group.change.number}>
                  <ActivityRow group={group} onOpen={setOpened} />
                </li>
              ))}
            </ul>
          </TooltipProvider>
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

function ActivityRow({
  group,
  onOpen,
}: {
  group: ChangeGroup;
  onOpen: (change: ProjectChange) => void;
}) {
  const [showDetails, setShowDetails] = useState(false);
  const { change, filenames } = group;
  const canOpen = filenames.length === 1 && change.has_content;

  return (
    <Tooltip open={showDetails} onOpenChange={setShowDetails}>
      <TooltipTrigger asChild>
        <button
          type="button"
          className="flex w-full flex-col justify-between gap-x-3 py-2 sm:flex-row sm:items-baseline text-left text-sm hover:text-foreground focus-visible:outline-hidden focus-visible:ring-1 focus-visible:ring-ring"
          onClick={(event) => {
            if (canOpen) {
              onOpen(change);
              return;
            }
            // Touch screens have no hover, so a tap shows the details instead.
            event.preventDefault();
            setShowDetails(true);
          }}
        >
          <span className="flex min-w-0 max-w-full flex-wrap items-baseline gap-x-1.5 sm:flex-nowrap">
            <span className="max-w-full truncate font-medium">{groupTarget(group)}</span>
            <span className="text-muted-foreground sm:shrink-0">{shortAction(change)}</span>
          </span>
          <time
            dateTime={change.created_at}
            className="shrink-0 text-xs text-muted-foreground"
          >
            {formatRelative(change.created_at)}
          </time>
        </button>
      </TooltipTrigger>
      <TooltipContent
        side="right"
        align="start"
        className="flex max-w-[min(24rem,calc(100vw-2rem))] flex-col gap-1.5 p-3 leading-relaxed"
      >
        <p className="break-words font-medium">
          {changeActor(change)} {groupAction(group)}
        </p>
        {filenames.length > 1 && (
          <p className="break-words text-muted-foreground">
            {filenames.slice(0, MAX_FILENAMES).join(", ")}
            {filenames.length > MAX_FILENAMES &&
              ` and ${filenames.length - MAX_FILENAMES} more`}
          </p>
        )}
        {change.proposal_title && (
          <p className="break-words">Suggestion: {change.proposal_title}</p>
        )}
        {change.suggested_update_id && change.proposed_by_name && (
          <p className="break-words">Suggested by {change.proposed_by_name}</p>
        )}
        {change.reason && <p className="break-words">Reason: {change.reason}</p>}
        <p className="text-muted-foreground">
          {new Date(change.created_at).toLocaleString()}
        </p>
      </TooltipContent>
    </Tooltip>
  );
}
