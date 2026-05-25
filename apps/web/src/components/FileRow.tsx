import {
  Archive,
  FileText,
  FilePenLine,
  FolderInput,
  MoreVertical,
  Pencil,
  RotateCcw,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";

import { DeleteFileDialog } from "@/components/DeleteFileDialog";
import { LabelChip } from "@/components/files/LabelChip";
import { StatusBadge } from "@/components/StatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { TRIDE_FILE_DRAG_TYPE } from "@/lib/dragTypes";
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
  onRowDoubleClick?: (event: ReactMouseEvent) => void;
  onEdit?: (file: ProjectFile) => void;
  onRename?: (file: ProjectFile) => void;
  onMove?: (file: ProjectFile) => void;
  onArchiveRestore?: (file: ProjectFile) => void;
  onDeleted?: (file: ProjectFile) => void;
};

export function FileRow({
  projectId,
  file,
  canDelete,
  selected = false,
  onRowClick,
  onRowDoubleClick,
  onEdit,
  onRename,
  onMove,
  onArchiveRestore,
  onDeleted,
}: Props) {
  const [deleteOpen, setDeleteOpen] = useState(false);
  // For UI-3 we always have exactly one attachment per file (the default-store
  // ingestion). Multi-store-per-project will surface a list later.
  const attachment = file.attachments[0];

  const interactive = Boolean(onRowClick);
  const directUpload = file.source_type === "direct_upload";
  const editable = Boolean(onEdit) && isEditableDirectUpload(file);
  const archived = Boolean(file.archived_at);
  const showMenu = canDelete && directUpload;
  const connectorPath =
    !directUpload && file.folder_display_path && file.folder_display_path !== "/"
      ? file.folder_display_path
      : null;

  return (
    <>
      <div
        role={interactive ? "button" : undefined}
        tabIndex={interactive ? 0 : undefined}
        aria-pressed={interactive ? selected : undefined}
        draggable={directUpload && Boolean(onMove)}
        onDragStart={(e) => {
          if (!directUpload || !onMove) return;
          e.dataTransfer.effectAllowed = "move";
          e.dataTransfer.setData(TRIDE_FILE_DRAG_TYPE, file.id);
        }}
        onClick={onRowClick}
        onDoubleClick={onRowDoubleClick}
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
          archived && "opacity-60",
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
            {connectorPath && (
              <>
                <span aria-hidden="true">·</span>
                <span className="truncate" title={connectorPath}>
                  {connectorPath}
                </span>
              </>
            )}
          </div>
        </div>

        {attachment?.label && (
          <div className="flex-shrink-0">
            <LabelChip label={attachment.label} summary={attachment.summary} />
          </div>
        )}

        {archived && (
          <Badge variant="secondary" className="shrink-0">
            Archived
          </Badge>
        )}

        {attachment && (
          <div className="flex-shrink-0">
            <StatusBadge status={attachment.status} />
          </div>
        )}

        {showMenu && (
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
                onSelect={(e) => {
                  e.stopPropagation();
                  onRename?.(file);
                }}
                className="gap-2"
              >
                <Pencil className="h-4 w-4" />
                Rename
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={(e) => {
                  e.stopPropagation();
                  onMove?.(file);
                }}
                className="gap-2"
              >
                <FolderInput className="h-4 w-4" />
                Move to
              </DropdownMenuItem>
              {editable && (
                <DropdownMenuItem
                  onSelect={(e) => {
                    e.stopPropagation();
                    onEdit?.(file);
                  }}
                  className="gap-2"
                >
                  <FilePenLine className="h-4 w-4" />
                  Edit
                </DropdownMenuItem>
              )}
              <DropdownMenuItem
                onSelect={(e) => {
                  e.stopPropagation();
                  onArchiveRestore?.(file);
                }}
                className="gap-2"
              >
                {archived ? (
                  <RotateCcw className="h-4 w-4" />
                ) : (
                  <Archive className="h-4 w-4" />
                )}
                {archived ? "Restore" : "Archive"}
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={(e) => {
                  e.stopPropagation();
                  setDeleteOpen(true);
                }}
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
        onDeleted={() => onDeleted?.(file)}
      />
    </>
  );
}

export function isEditableDirectUpload(file: ProjectFile): boolean {
  if (file.source_type !== "direct_upload") return false;
  const name = file.filename.toLowerCase();
  return name.endsWith(".md") || name.endsWith(".txt");
}
