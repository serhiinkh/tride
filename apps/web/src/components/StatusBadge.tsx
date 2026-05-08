import { CheckCircle2, Loader2, XCircle } from "lucide-react";

import { cn } from "@/lib/utils";

/** Status enum used by StoreFile / ingestion progress. */
export type IngestionStatus = "in_progress" | "completed" | "failed";

const CONFIG: Record<
  IngestionStatus,
  { Icon: typeof Loader2; className: string; label: string }
> = {
  in_progress: {
    Icon: Loader2,
    className: "text-amber-500 animate-spin",
    label: "Processing",
  },
  completed: {
    Icon: CheckCircle2,
    className: "text-emerald-500",
    label: "Ready",
  },
  failed: {
    Icon: XCircle,
    className: "text-destructive",
    label: "Failed",
  },
};

/**
 * File ingestion status as a single colored icon. The label moves into a
 * `title` tooltip so the row stays quiet — the color + glyph carries the
 * meaning at a glance, and hovering surfaces the word.
 */
export function StatusBadge({ status }: { status: IngestionStatus }) {
  const { Icon, className, label } = CONFIG[status];
  return (
    <span
      title={label}
      aria-label={label}
      className="inline-flex items-center justify-center"
    >
      <Icon className={cn("size-4", className)} />
    </span>
  );
}
