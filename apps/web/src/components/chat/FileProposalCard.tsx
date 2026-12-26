import { Loader2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { ReasonDialog } from "@/components/files/ReasonDialog";
import { SuggestedUpdateDiff } from "@/components/files/SuggestedUpdateDiff";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useFile } from "@/hooks/useFiles";
import {
  useApplySuggestedUpdate,
  useSetSuggestedUpdateStatus,
  useSuggestedUpdate,
  useSuggestedUpdatePreview,
} from "@/hooks/useSuggestedUpdates";
import type { SuggestedUpdateRef } from "@/lib/api";
import { readOnlyMessage } from "@/lib/fileEditing";

/** A file change the chat prepared or looked up. The file changes only when the person applies it
 *  here or on the Suggestions page, and both show the same state. */
export function FileProposalCard({
  projectId,
  proposal,
  collapsed = false,
}: {
  projectId: string;
  proposal: SuggestedUpdateRef;
  /** Start without the diff. For answers that show several changes. */
  collapsed?: boolean;
}) {
  const update = useSuggestedUpdate(projectId, proposal.suggested_update_id);
  const apply = useApplySuggestedUpdate(projectId);
  const setStatus = useSetSuggestedUpdateStatus(projectId);
  const [dismissing, setDismissing] = useState(false);
  const [showDiff, setShowDiff] = useState(!collapsed);

  const item = update.data;
  const file = useFile(projectId, item ? proposal.file_id : undefined);
  const readOnly = readOnlyMessage(file.data);
  const preview = useSuggestedUpdatePreview(projectId, showDiff ? item : undefined);
  const conflict = preview.data?.state === "conflict";
  const overwriteSha256 = conflict && preview.data?.after != null ? preview.data.sha256 : null;
  const isBusy = apply.isPending || setStatus.isPending;
  const isGone = update.error?.status === 404;
  const state = isGone
    ? "File deleted"
    : item?.status === "resolved"
      ? "Done"
      : item?.status === "dismissed"
        ? "Dismissed"
        : null;

  const onApply = () =>
    apply.mutate({
      suggestedUpdateId: proposal.suggested_update_id,
      overwriteSha256: overwriteSha256 ?? undefined,
    }, {
      onSuccess: () => toast.success(readOnly ? "Added as note" : "Change applied"),
      onError: (error) => {
        void update.refetch();
        toast.error("Could not apply the change", {
          description:
            error.status === 409
              ? "The file changed since. Check the change again."
              : error.detail(),
        });
      },
    });

  const onDone = () =>
    setStatus.mutate(
      { suggestedUpdateId: proposal.suggested_update_id, status: "resolved" },
      {
        onError: (error) =>
          toast.error("Could not close the change", { description: error.detail() }),
      },
    );

  const onDismiss = (reason?: string) =>
    setStatus.mutate(
      { suggestedUpdateId: proposal.suggested_update_id, status: "dismissed", reason },
      {
        onSuccess: () => setDismissing(false),
        onError: (error) =>
          toast.error("Could not dismiss the change", { description: error.detail() }),
      },
    );

  return (
    <Card className="overflow-hidden p-0" role="group" aria-label={`Change to ${proposal.filename}`}>
      <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
        <div className="min-w-0 flex-1 basis-48">
          <p className="break-words text-sm font-medium">{proposal.title}</p>
          <p className="mt-0.5 break-words text-xs text-muted-foreground">
            {isGone ? (
              proposal.filename
            ) : (
              <Link
                to={`/projects/${projectId}/files/${proposal.file_id}`}
                className="underline-offset-4 hover:text-foreground hover:underline"
              >
                {proposal.filename}
              </Link>
            )}
            {` · ${proposal.lines_added} added, ${proposal.lines_removed} removed`}
          </p>
          {readOnly && !state && <p className="mt-1 text-xs text-muted-foreground">{readOnly}</p>}
        </div>
        {state ? (
          <span className="text-sm text-muted-foreground">{state}</span>
        ) : update.isError ? (
          <Button size="sm" variant="outline" onClick={() => void update.refetch()}>
            Try again
          </Button>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            {collapsed && (
              <Button
                size="sm"
                variant="ghost"
                disabled={!item}
                aria-expanded={showDiff}
                onClick={() => setShowDiff((shown) => !shown)}
              >
                {showDiff ? "Hide change" : "Show change"}
              </Button>
            )}
            <Button size="sm" variant="outline" disabled={!item || isBusy} onClick={() => (conflict ? onDismiss() : setDismissing(true))}>
              {conflict ? "Keep current text" : "Dismiss"}
            </Button>
            {readOnly && (
              <Button size="sm" variant="outline" disabled={!item || isBusy} onClick={onDone}>
                Mark as done
              </Button>
            )}
            {conflict && !overwriteSha256 ? null : (
              <Button
                size="sm"
                variant={conflict ? "outline" : "default"}
                disabled={!item || isBusy || preview.isFetching || preview.data?.state === "invalid"}
                onClick={onApply}
              >
                {apply.isPending && <Loader2 data-icon="inline-start" className="animate-spin" />}
                {conflict ? "Use suggested text" : readOnly ? "Add as note" : "Apply"}
              </Button>
            )}
          </div>
        )}
      </div>
      {showDiff && item?.status === "open" && (
        <div className="max-h-96 overflow-y-auto border-t scrollbar-thin">
          <SuggestedUpdateDiff projectId={projectId} item={item} filename={proposal.filename} split={false} />
        </div>
      )}
      {dismissing && (
        <ReasonDialog
          title="Dismiss this change?"
          description={proposal.title}
          confirmLabel="Dismiss"
          isPending={setStatus.isPending}
          onConfirm={onDismiss}
          onClose={() => setDismissing(false)}
        />
      )}
    </Card>
  );
}
