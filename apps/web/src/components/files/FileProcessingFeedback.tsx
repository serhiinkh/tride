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
  className,
}: { projectId: string; file: ProjectFile; canRetry: boolean; className?: string }) {
  const retry = useRetryFile(projectId);
  const attachment = processingAttachment(file.attachments);
  if (!attachment) return null;

  return (
    <div className={cn(
      // Below the name in a narrow row, beside it where there is room.
      "order-last flex w-full flex-col items-start gap-1 @xl/file-row:order-none @xl/file-row:w-auto @xl/file-row:items-end",
      attachment.status === "failed" ? "@xl/file-row:max-w-xs" : "shrink-0",
      className,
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
