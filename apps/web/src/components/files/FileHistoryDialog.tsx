import { Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { TextDiff } from "@/components/files/TextDiff";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useChangeContent, useChanges, useRestoreVersion } from "@/hooks/useChanges";
import { useFileText } from "@/hooks/useFiles";
import type { ProjectChange } from "@/lib/api";
import { changeAction, changeActor, changeProposer } from "@/lib/changes";
import { cn, formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  fileId: string;
  filename: string;
  /** The change to show first. Defaults to the newest one with saved text. */
  initialChange?: ProjectChange;
  /** Set while the editor has edits that restoring would replace. */
  hasUnsavedChanges?: boolean;
  onClose: () => void;
};

/** Mount it only while open, so each opening starts from the newest change. */
export function FileHistoryDialog({
  projectId,
  fileId,
  filename,
  initialChange,
  hasUnsavedChanges = false,
  onClose,
}: Props) {
  const history = useChanges(projectId, { fileId });
  const [picked, setPicked] = useState(initialChange);
  const selected =
    picked ?? history.changes.find((change) => change.has_content) ?? history.changes[0];

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="flex h-[85vh] max-w-[min(72rem,calc(100vw-2rem))] flex-col gap-0 p-0">
        <DialogHeader className="border-b px-4 py-3 pr-12">
          <DialogTitle className="truncate text-base">{filename}</DialogTitle>
          <DialogDescription className="text-xs">
            Who changed this file, and what they changed.
          </DialogDescription>
        </DialogHeader>
        {history.isLoading ? (
          <Message>
            <Loader2 className="mr-2 size-4 animate-spin" />
            Loading history
          </Message>
        ) : history.isError ? (
          <Message>Could not load the history. Close this and try again.</Message>
        ) : !selected ? (
          <Message>
            No changes recorded yet. History starts with the next change to this file.
          </Message>
        ) : (
          <div className="grid min-h-0 flex-1 grid-rows-[minmax(0,2fr)_minmax(0,3fr)] md:grid-cols-[18rem_minmax(0,1fr)] md:grid-rows-1">
            <div className="scrollbar-thin overflow-y-auto border-b md:border-b-0 md:border-r">
              <ul aria-label="Changes, newest first" className="flex flex-col">
                {history.changes.map((change) => (
                  <li key={change.number}>
                    <button
                      type="button"
                      aria-current={change.number === selected.number}
                      onClick={() => setPicked(change)}
                      className={cn(
                        "flex w-full flex-col gap-1 border-b border-l-2 px-3 py-2.5 text-left transition-colors",
                        change.number === selected.number
                          ? "border-l-primary bg-muted/50"
                          : "border-l-transparent hover:bg-muted/30",
                      )}
                    >
                      <ChangeSummary change={change} />
                    </button>
                  </li>
                ))}
              </ul>
              {history.hasNextPage && (
                <div className="p-2">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="w-full"
                    disabled={history.isFetchingNextPage}
                    onClick={() => void history.fetchNextPage()}
                  >
                    Show older changes
                  </Button>
                </div>
              )}
            </div>
            <ChangeDetail
              key={selected.number}
              projectId={projectId}
              change={selected}
              hasUnsavedChanges={hasUnsavedChanges}
              onRestored={onClose}
            />
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function ChangeSummary({ change }: { change: ProjectChange }) {
  const time = (
    <time dateTime={change.created_at} title={new Date(change.created_at).toLocaleString()}>
      {formatRelative(change.created_at)}
    </time>
  );
  if (change.action === "baseline") {
    return (
      <>
        <span className="text-sm">Before history began</span>
        <span className="text-xs text-muted-foreground">Saved {time}</span>
      </>
    );
  }
  return (
    <>
      <span className="break-words text-sm">
        <span className="font-medium">{changeActor(change)}</span>{" "}
        {changeAction(change, "this file")}
      </span>
      {change.reason && (
        <span className="line-clamp-2 break-words text-xs">{change.reason}</span>
      )}
      <span className="text-xs text-muted-foreground">{time}</span>
    </>
  );
}

function ChangeDetail({
  projectId,
  change,
  hasUnsavedChanges,
  onRestored,
}: {
  projectId: string;
  change: ProjectChange;
  hasUnsavedChanges: boolean;
  onRestored: () => void;
}) {
  const content = useChangeContent(projectId, change.has_content ? change.number : undefined);
  const current = useFileText(projectId, change.file_id, change.has_content);
  const restore = useRestoreVersion(projectId, change.file_id);
  const proposer = changeProposer(change);
  const isCurrent = current.data?.sha256 === change.after_sha256;

  const restoreVersion = () => {
    if (!current.data) return;
    restore.mutate(
      { number: change.number, expectedSha256: current.data.sha256 },
      {
        onSuccess: () => {
          toast.success("Version restored");
          onRestored();
        },
        onError: (err) =>
          err.status === 409
            ? toast.error("The file changed in the meantime", {
                description: "Check the latest change, then restore again.",
              })
            : toast.error("Could not restore this version", { description: err.detail() }),
      },
    );
  };

  return (
    <section className="flex min-h-0 min-w-0 flex-col" aria-label="Selected change">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b px-4 py-3">
        <dl className="flex min-w-0 flex-1 flex-col gap-1 text-sm">
          {change.suggested_update_id && (
            <Fact label="Suggestion">{change.proposal_title}</Fact>
          )}
          {proposer && <Fact label="Suggested by">{proposer}</Fact>}
          {change.proposal_rationale && (
            <Fact label="Why it was suggested">{change.proposal_rationale}</Fact>
          )}
          {change.action !== "baseline" && (
            <Fact label="Reason">
              {change.reason ?? <span className="text-muted-foreground">Not given</span>}
            </Fact>
          )}
        </dl>
        {isCurrent ? (
          <span className="text-xs text-muted-foreground">Current version</span>
        ) : (
          current.data &&
          content.data && (
            <div className="flex flex-col items-end gap-1">
              <Button
                size="sm"
                variant="outline"
                disabled={hasUnsavedChanges || restore.isPending}
                onClick={restoreVersion}
              >
                {restore.isPending && (
                  <Loader2 data-icon="inline-start" className="animate-spin" />
                )}
                Restore this version
              </Button>
              {hasUnsavedChanges && (
                <span className="text-xs text-muted-foreground">
                  Save your edits first
                </span>
              )}
            </div>
          )
        )}
      </div>
      {!change.has_content ? (
        <Message>This change has no saved text to compare.</Message>
      ) : content.isLoading ? (
        <Message>
          <Loader2 className="mr-2 size-4 animate-spin" />
          Loading changes
        </Message>
      ) : content.isError ? (
        <Message>Could not load this version.</Message>
      ) : content.data ? (
        <>
          {content.data.before_missing && (
            <p className="border-b bg-muted/30 px-4 py-2 text-xs text-muted-foreground">
              The text before this change was not saved, so all of it shows as added.
            </p>
          )}
          <TextDiff
            before={content.data.before ?? ""}
            after={content.data.after}
            beforeTitle="Before"
            afterTitle="After"
            className="scrollbar-thin flex-1"
          />
        </>
      ) : null}
    </section>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap gap-x-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

function Message({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-1 items-center justify-center p-6 text-center text-sm text-muted-foreground">
      {children}
    </div>
  );
}
