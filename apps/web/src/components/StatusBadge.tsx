import { Badge } from "@/components/ui/badge";

/** Status enum used by StoreFile / ingestion progress. */
export type IngestionStatus = "in_progress" | "completed" | "failed";

const VARIANT: Record<
  IngestionStatus,
  "default" | "success" | "destructive" | "warning"
> = {
  in_progress: "warning",
  completed: "success",
  failed: "destructive",
};

const LABEL: Record<IngestionStatus, string> = {
  in_progress: "Processing",
  completed: "Ready",
  failed: "Failed",
};

export function StatusBadge({ status }: { status: IngestionStatus }) {
  return <Badge variant={VARIANT[status]}>{LABEL[status]}</Badge>;
}
