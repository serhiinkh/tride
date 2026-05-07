import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { api, ApiError } from "@/lib/api";

export type SelectionTarget =
  | { kind: "folder"; id: string; name: string }
  | { kind: "file"; id: string; name: string };

type Props = {
  projectId: string;
  targets: SelectionTarget[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDeleted?: () => void;
};

/**
 * Confirms then sequentially deletes a mixed selection of folders and files.
 * Folder deletions cascade to nested files server-side, so the dialog warns
 * about the recursive impact.
 *
 * Sequential rather than parallel because the API is project-scoped and the
 * destructive intent is small enough that a tight loop is fine; bumping a
 * single sticky toast as we go gives a sense of progress.
 */
export function BulkDeleteDialog({
  projectId,
  targets,
  open,
  onOpenChange,
  onDeleted,
}: Props) {
  const qc = useQueryClient();
  const [running, setRunning] = useState(false);

  const folderCount = targets.filter((t) => t.kind === "folder").length;
  const fileCount = targets.filter((t) => t.kind === "file").length;

  const onConfirm = async () => {
    setRunning(true);
    const toastId = toast.loading(`Deleting 0 / ${targets.length}…`);
    let done = 0;
    const failed: { name: string; reason: string }[] = [];

    // Delete folders first so we don't waste API calls deleting files that
    // are about to vanish via folder cascade anyway.
    const ordered = [
      ...targets.filter((t) => t.kind === "folder"),
      ...targets.filter((t) => t.kind === "file"),
    ];
    for (const t of ordered) {
      try {
        if (t.kind === "folder") {
          await api.folders.delete(projectId, t.id);
        } else {
          await api.files.delete(projectId, t.id);
        }
      } catch (err) {
        failed.push({
          name: t.name,
          reason: err instanceof ApiError ? err.detail() : String(err),
        });
      }
      done += 1;
      toast.loading(`Deleting ${done} / ${targets.length}…`, { id: toastId });
    }

    qc.invalidateQueries({ queryKey: ["projects", projectId, "folders"] });
    qc.invalidateQueries({ queryKey: ["projects", projectId, "files"] });

    if (failed.length === 0) {
      toast.success(`Deleted ${done} ${done === 1 ? "item" : "items"}`, {
        id: toastId,
      });
    } else {
      toast.error(
        `${done - failed.length} deleted, ${failed.length} failed`,
        {
          id: toastId,
          description: failed
            .slice(0, 5)
            .map((f) => `${f.name}: ${f.reason}`)
            .join(" · "),
        },
      );
    }

    setRunning(false);
    onOpenChange(false);
    onDeleted?.();
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!running) onOpenChange(o);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Delete {targets.length} item{targets.length === 1 ? "" : "s"}?</DialogTitle>
          <DialogDescription>
            {summaryLine(folderCount, fileCount)}
            {folderCount > 0 && (
              <>
                {" "}
                Deleting a folder also removes every file and subfolder inside
                it.
              </>
            )}{" "}
            This cannot be undone.
          </DialogDescription>
        </DialogHeader>

        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            onClick={() => onOpenChange(false)}
            disabled={running}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={onConfirm}
            disabled={running}
          >
            {running ? "Deleting…" : `Delete ${targets.length}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function summaryLine(folderCount: number, fileCount: number): string {
  const parts: string[] = [];
  if (folderCount > 0) {
    parts.push(`${folderCount} ${folderCount === 1 ? "folder" : "folders"}`);
  }
  if (fileCount > 0) {
    parts.push(`${fileCount} ${fileCount === 1 ? "file" : "files"}`);
  }
  return parts.length > 0 ? `Selected: ${parts.join(" + ")}.` : "";
}
