import { plainExcerpt } from "@/lib/citations";
import { Badge } from "@/components/ui/badge";

type Props = {
  label: string;
  /** Optional: surface the file's auto-generated summary on hover. */
  summary?: string | null;
};

/** One topic of a file. Muted, so it sits visually below status badges. */
export function LabelChip({ label, summary }: Props) {
  return (
    <Badge
      variant="default"
      className="min-w-0 max-w-full bg-muted text-muted-foreground hover:bg-muted"
      title={summary ? `${label}\n${plainExcerpt(summary)}` : label}
    >
      <span className="truncate">{label}</span>
    </Badge>
  );
}
