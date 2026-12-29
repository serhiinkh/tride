import { Link } from "react-router-dom";

import { Badge, badgeVariants } from "@/components/ui/badge";
import { useSuggestedUpdates } from "@/hooks/useSuggestedUpdates";
import type { ProjectFile } from "@/lib/api";
import { cn } from "@/lib/utils";

/** Shows that a file is public, has notes, or suggestions waiting, and opens them. The row around it
 *  may select or drag, so the links keep their own clicks and keys. */
export function FileBadges({ projectId, file }: { projectId: string; file: ProjectFile }) {
  const open = useSuggestedUpdates(projectId, "open");
  const waiting = (open.data ?? []).filter((item) => item.target_file_id === file.id);
  const notes = file.note_count ?? 0;
  if (waiting.length === 0 && notes === 0 && !file.is_public) return null;
  return (
    <div className="order-last flex basis-full flex-wrap items-center gap-2 pl-12 @xl/file-row:order-none @xl/file-row:basis-auto @xl/file-row:pl-0">
      {file.is_public && <PublicBadge />}
      {notes > 0 && (
        <CountBadge to={`/projects/${projectId}/files/${file.id}`} label="Notes" count={notes} />
      )}
      {waiting.length > 0 && (
        <CountBadge
          to={`/projects/${projectId}/suggestions/${waiting[0].id}`}
          label="Suggestions"
          count={waiting.length}
          highlight
        />
      )}
    </div>
  );
}

export function PublicBadge() {
  return (
    <Badge variant="secondary" className="shrink-0" title="Anyone with the link can open this file in Google Drive">
      Public
    </Badge>
  );
}

function CountBadge({
  to,
  label,
  count,
  highlight = false,
}: {
  to: string;
  label: string;
  count: number;
  highlight?: boolean;
}) {
  return (
    <Link
      to={to}
      draggable={false}
      className={cn(badgeVariants({ variant: "outline" }), "gap-1.5 bg-background pr-1 hover:bg-accent")}
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => event.stopPropagation()}
    >
      {label}
      <span
        className={cn(
          "inline-flex h-4 min-w-4 items-center justify-center rounded-full px-1 text-[11px] leading-none tabular-nums",
          highlight ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground",
        )}
      >
        {count}
      </span>
    </Link>
  );
}
