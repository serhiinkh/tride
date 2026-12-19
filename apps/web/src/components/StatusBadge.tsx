import { Badge } from "@/components/ui/badge";

export type IngestionStatus = "in_progress" | "completed" | "failed";

const LABELS: Record<IngestionStatus, string> = {
  in_progress: "Processing",
  completed: "Ready",
  failed: "Failed",
};

/** Readable status text, including for users who cannot distinguish colors. */
export function StatusBadge({ status }: { status: IngestionStatus }) {
  return (
    <Badge variant={status === "failed" ? "destructive" : "secondary"}>
      {LABELS[status]}
    </Badge>
  );
}
