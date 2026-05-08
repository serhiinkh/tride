import { FileText, MoreVertical, Trash2 } from "lucide-react";
import { useState } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";

import { DeleteFileDialog } from "@/components/DeleteFileDialog";
import { LabelChip } from "@/components/files/LabelChip";
import { StatusBadge } from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";
import type { ProjectFile } from "@/lib/api";
import { formatBytes, formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  file: ProjectFile;
  /** When true, the actions menu (Delete) is shown. */
  canDelete: boolean;
  /** Multi-select state from the page. Optional so chat-tab citation panels
   *  (or any other consumer) can render FileRow without selection support. */
  selected?: boolean;
  /** Drive-style row click — receives the event for shift/meta inspection. */
  onRowClick?: (event: ReactMouseEvent) => void;
};

export function FileRow({
  projectId,
  file,
  canDelete,
  selected = false,
  onRowClick,
}: Props) {
  const [deleteOpen, setDeleteOpen] = useState(false);
  // For UI-3 we always have exactly one attachment per file (the default-store
  // ingestion). Multi-store-per-project will surface a list later.
  const attachment = file.attachments[0];

  const interactive = Boolean(onRowClick);

  return (
    <>
      <div
        role={interactive ? "button" : undefined}
        tabIndex={interactive ? 0 : undefined}
        aria-pressed={interactive ? selected : undefined}
        onClick={onRowClick}
        onKeyDown={(e) => {
          if (!onRowClick) return;
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onRowClick(e as unknown as ReactMouseEvent);
          }
        }}
        className={cn(
          "group flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0 transition-colors",
          interactive && "cursor-pointer",
          selected ? "bg-primary/10 hover:bg-primary/15" : "hover:bg-muted/30",
        )}
      >
        <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
          <FileText className="h-4 w-4" />
        </div>

        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{file.filename}</div>
          <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
            <span>{formatBytes(file.byte_size)}</span>
            <span aria-hidden="true">·</span>
            <span>Added {formatRelative(file.created_at)}</span>
          </div>
        </div>

        {attachment?.label && (
          <div className="flex-shrink-0">
            <LabelChip label={attachment.label} summary={attachment.summary} />
          </div>
        )}

        {attachment && (
          <div className="flex-shrink-0">
            <StatusBadge status={attachment.status} />
          </div>
        )}

        {canDelete && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="h-8 w-8 text-muted-foreground"
                aria-label="File actions"
                onClick={(e) => e.stopPropagation()}
              >
                <MoreVertical className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-40">
              <DropdownMenuItem
                onSelect={() => setDeleteOpen(true)}
                className="gap-2 text-destructive focus:text-destructive"
              >
                <Trash2 className="h-4 w-4" />
                Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>

      <DeleteFileDialog
        projectId={projectId}
        file={file}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
      />
    </>
  );
}
