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
import { useArchiveFile, useRestoreFile } from "@/hooks/useFiles";
import type { ProjectFile } from "@/lib/api";

type Props = {
  projectId: string;
  file: ProjectFile | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChanged?: () => void;
};

export function ArchiveFileDialog({
  projectId,
  file,
  open,
  onOpenChange,
  onChanged,
}: Props) {
  const archiveFile = useArchiveFile(projectId);
  const restoreFile = useRestoreFile(projectId);
  const archived = Boolean(file?.archived_at);
  const mutation = archived ? restoreFile : archiveFile;

  const onConfirm = () => {
    if (!file) return;
    mutation.mutate(file.id, {
      onSuccess: () => {
        toast.success(`${archived ? "Restored" : "Archived"} "${file.filename}"`);
        onOpenChange(false);
        onChanged?.();
      },
      onError: (err) => {
        toast.error(archived ? "Restore failed" : "Archive failed", {
          description: err.message,
        });
      },
    });
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!mutation.isPending) onOpenChange(nextOpen);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{archived ? "Restore file?" : "Archive file?"}</DialogTitle>
          <DialogDescription>
            {archived ? (
              <>
                Restore{" "}
                <span className="font-semibold text-foreground">
                  "{file?.filename}"
                </span>{" "}
                to search, chat, and MCP answers.
              </>
            ) : (
              <>
                Archive{" "}
                <span className="font-semibold text-foreground">
                  "{file?.filename}"
                </span>
                . It will stay in Context, but disappear from search, chat, and MCP
                answers.
              </>
            )}
          </DialogDescription>
        </DialogHeader>

        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            onClick={() => onOpenChange(false)}
            disabled={mutation.isPending}
          >
            Cancel
          </Button>
          <Button type="button" onClick={onConfirm} disabled={mutation.isPending}>
            {mutation.isPending
              ? archived
                ? "Restoring..."
                : "Archiving..."
              : archived
                ? "Restore file"
                : "Archive file"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
