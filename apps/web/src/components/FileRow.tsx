import { FileText, MoreVertical, Trash2 } from "lucide-react";
import { useState } from "react";

import { DeleteFileDialog } from "@/components/DeleteFileDialog";
import { StatusBadge } from "@/components/StatusBadge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { ProjectFile } from "@/lib/api";
import { formatBytes, formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  file: ProjectFile;
  /** When true, the actions menu (Delete) is shown. Hidden for non-members
   *  in the future when read-only roles exist. */
  canDelete: boolean;
};

export function FileRow({ projectId, file, canDelete }: Props) {
  const [deleteOpen, setDeleteOpen] = useState(false);
  // For UI-3 we always have exactly one attachment per file (the default-store
  // ingestion). Multi-store-per-project will surface a list later.
  const attachment = file.attachments[0];

  return (
    <>
      <div className="flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0 hover:bg-muted/30 transition-colors">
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
