import { Tag } from "lucide-react";

import { Badge } from "@/components/ui/badge";

type Props = {
  label: string;
  /** Optional: surface the file's auto-generated summary on hover. */
  summary?: string | null;
};

/**
 * Small chip that surfaces the auto-generated category label on a file
 * row. Uses the muted "default" badge variant so it sits visually below
 * status badges (which carry actionable color), and tucks the full
 * summary into the title attribute as a low-effort tooltip.
 */
export function LabelChip({ label, summary }: Props) {
  return (
    <Badge
      variant="default"
      className="min-w-0 max-w-full gap-1 bg-muted text-muted-foreground hover:bg-muted"
      title={summary ? `${label}\n${summary}` : label}
    >
      <Tag className="size-3" />
      <span className="truncate">{label}</span>
    </Badge>
  );
}
