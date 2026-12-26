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
import { useArchiveFolder, useRestoreFolder } from "@/hooks/useFolders";
import { type Folder } from "@/lib/api";

type Props = {
  projectId: string;
  folder: Folder | null;
  onOpenChange: (open: boolean) => void;
  onChanged?: () => void;
};

export function ArchiveFolderDialog({
  projectId,
  folder,
  onOpenChange,
  onChanged,
}: Props) {
  const archiveFolder = useArchiveFolder(projectId);
  const restoreFolder = useRestoreFolder(projectId);
  const archived = Boolean(folder?.archived_at);
  const mutation = archived ? restoreFolder : archiveFolder;

  const onConfirm = () => {
    if (!folder) return;
    mutation.mutate(folder.id, {
      onSuccess: () => {
        toast.success(`${archived ? "Restored" : "Archived"} folder "${folder.name}"`);
        onOpenChange(false);
        onChanged?.();
      },
      onError: (err) =>
        toast.error(archived ? "Restore failed" : "Archive failed", {
          description: err.message,
        }),
    });
  };

  return (
    <Dialog
      open={!!folder}
      onOpenChange={(nextOpen) => {
        if (!mutation.isPending) onOpenChange(nextOpen);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{archived ? "Restore folder?" : "Archive folder?"}</DialogTitle>
          <DialogDescription>
            {archived ? (
              <>
                Restore{" "}
                <span className="font-semibold text-foreground">
                  "{folder?.name}"
                </span>{" "}
                and its nested folders and files to search, chat, and MCP answers.
              </>
            ) : (
              <>
                Archive{" "}
                <span className="font-semibold text-foreground">
                  "{folder?.name}"
                </span>{" "}
                and every nested folder and file. They will stay in Context, but
                disappear from search, chat, and MCP answers.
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
                ? "Restore folder"
                : "Archive folder"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
