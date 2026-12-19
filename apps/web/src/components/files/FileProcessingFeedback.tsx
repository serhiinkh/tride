import { toast } from "sonner";

import { StatusBadge } from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import { useRetryFile } from "@/hooks/useFiles";
import type { ProjectFile } from "@/lib/api";
import { processingAttachment, processingFailureMessage } from "@/lib/fileProcessing";
import { cn } from "@/lib/utils";

export function FileProcessingFeedback({
  projectId,
  file,
  canRetry,
}: { projectId: string; file: ProjectFile; canRetry: boolean }) {
  const retry = useRetryFile(projectId);
  const attachment = processingAttachment(file.attachments);
  if (!attachment) return null;

  return (
    <div className={cn(
      "flex flex-col gap-1",
      attachment.status === "failed"
        ? "order-last w-full items-start @xl/file-row:order-none @xl/file-row:w-auto @xl/file-row:max-w-xs @xl/file-row:items-end"
        : "shrink-0 items-end",
    )} onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => event.stopPropagation()}>
      <div className="flex items-center gap-2">
        <StatusBadge status={attachment.status} />
        {attachment.status === "failed" && canRetry && !file.archived_at && (
          <Button type="button" variant="outline" size="sm" disabled={retry.isPending}
            aria-label={`Retry processing ${file.filename}`}
            onClick={() => retry.mutate(file.id, {
              onSuccess: () => toast.success("Processing queued"),
              onError: (error) => toast.error("Couldn't retry processing", { description: error.detail() }),
            })}>
            {retry.isPending ? "Retrying…" : "Retry"}
          </Button>
        )}
      </div>
      {attachment.status === "failed" && (
        <p className="text-xs text-muted-foreground @xl/file-row:text-right">
          {processingFailureMessage(attachment.error)}
        </p>
      )}
      {attachment.status === "in_progress" && attachment.pending_chunk_count != null
        && attachment.pending_chunk_count > 0 && (
          <p className="text-xs text-muted-foreground">
            {attachment.pending_chunk_count} chunk{attachment.pending_chunk_count === 1 ? "" : "s"} remaining
          </p>
        )}
    </div>
  );
}
