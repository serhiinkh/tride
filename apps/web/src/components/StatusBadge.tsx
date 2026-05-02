import { Badge } from "@/components/ui/badge";
import type { VsfStatus } from "@/lib/api";

const VARIANT: Record<
  VsfStatus,
  "default" | "success" | "destructive" | "warning"
> = {
  in_progress: "warning",
  completed: "success",
  failed: "destructive",
};

const LABEL: Record<VsfStatus, string> = {
  in_progress: "Processing",
  completed: "Ready",
  failed: "Failed",
};

export function StatusBadge({ status }: { status: VsfStatus }) {
  return <Badge variant={VARIANT[status]}>{LABEL[status]}</Badge>;
}
