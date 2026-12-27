import { FileText, MoreVertical } from "lucide-react";
import { useState } from "react";
import type { MouseEvent as ReactMouseEvent } from "react";

import { DeleteFileDialog } from "@/components/DeleteFileDialog";
import { FileNameLink } from "@/components/files/FileNameLink";
import { FileSuggestionsLink } from "@/components/files/FileSuggestionsLink";
import { FileTags } from "@/components/files/FileTags";
import { FileProcessingFeedback } from "@/components/files/FileProcessingFeedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { TRIDE_FILE_DRAG_TYPE } from "@/lib/dragTypes";
import { documentKindLabel } from "@/lib/filePreview";
import { cn } from "@/lib/utils";
import type { ProjectFile } from "@/lib/api";
import { formatBytes, formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  file: ProjectFile;
  /** When true, the actions menu is shown. */
  canModify: boolean;
  /** Adds Delete to the menu. */
  canDelete: boolean;
  /** Multi-select state from the page. Optional so chat-tab citation panels
   *  (or any other consumer) can render FileRow without selection support. */
  selected?: boolean;
  /** Drive-style row click — receives the event for shift/meta inspection. */
  onRowClick?: (event: ReactMouseEvent) => void;
  onRowDoubleClick?: (event: ReactMouseEvent) => void;
  onOpen?: (file: ProjectFile) => void;
  onRename?: (file: ProjectFile) => void;
  onMove?: (file: ProjectFile) => void;
  onArchiveRestore?: (file: ProjectFile) => void;
  onDeleted?: (file: ProjectFile) => void;
};

export function FileRow({
  projectId,
  file,
  canModify,
  canDelete,
  selected = false,
  onRowClick,
  onRowDoubleClick,
  onOpen,
  onRename,
  onMove,
  onArchiveRestore,
  onDeleted,
}: Props) {
  const [deleteOpen, setDeleteOpen] = useState(false);
  // For UI-3 we always have exactly one attachment per file (the default-store
  // ingestion). Multi-store-per-project will surface a list later.
  const attachment = file.attachments[0];
  const kind = documentKindLabel(file.document_kind);

  const interactive = Boolean(onRowClick);
  const directUpload = file.source_type === "direct_upload";
  const archived = Boolean(file.archived_at);
  const showMenu = canModify && directUpload;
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
          "@container/file-row group flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-3 last:border-b-0 transition-colors",
          interactive && "cursor-pointer",
          archived && "opacity-60",
          selected ? "bg-primary/10 hover:bg-primary/15" : "hover:bg-muted/30",
        )}
      >
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
          <FileText className="h-4 w-4" />
        </div>
        <div className="min-w-0 flex-1">
          <FileNameLink projectId={projectId} file={file} />
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <FileTags tags={file.tags ?? []} summary={attachment?.summary} />
            {kind && (
              <>
                <span>{kind}</span>
                <span aria-hidden="true">·</span>
              </>
            )}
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

        {archived && (
          <Badge variant="secondary" className="shrink-0">
            Archived
          </Badge>
        )}

        <FileSuggestionsLink projectId={projectId} fileId={file.id} />

        <FileProcessingFeedback projectId={projectId} file={file} canRetry={canModify}
          className="pl-12 @xl/file-row:pl-0" />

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

                Rename
              </DropdownMenuItem>
              <DropdownMenuItem
                onSelect={(e) => {
                  e.stopPropagation();
                  onMove?.(file);
                }}
                className="gap-2"
              >

                Move to
              </DropdownMenuItem>
              {onOpen && (
                <DropdownMenuItem
                  onSelect={(e) => {
                    e.stopPropagation();
                    onOpen(file);
                  }}
                  className="gap-2"
                >

                  Open
                </DropdownMenuItem>
              )}
              <DropdownMenuItem
                onSelect={(e) => {
                  e.stopPropagation();
                  onArchiveRestore?.(file);
                }}
                className="gap-2"
              >

                {archived ? "Restore" : "Archive"}
              </DropdownMenuItem>
              {canDelete && (
                <DropdownMenuItem
                  onSelect={(e) => {
                    e.stopPropagation();
                    setDeleteOpen(true);
                  }}
                  className="gap-2 text-destructive focus:text-destructive"
                >

                  Delete
                </DropdownMenuItem>
              )}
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
