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
import { useDeleteFolder } from "@/hooks/useFolders";
import { type Folder } from "@/lib/api";

type Props = {
  projectId: string;
  folder: Folder | null;
  /** Number of files in the subtree; rendered as a warning. */
  fileCount: number;
  onOpenChange: (open: boolean) => void;
  onDeleted?: () => void;
};

export function DeleteFolderDialog({
  projectId,
  folder,
  fileCount,
  onOpenChange,
  onDeleted,
}: Props) {
  const del = useDeleteFolder(projectId);

  const onConfirm = () => {
    if (!folder) return;
    del.mutate(folder.id, {
      onSuccess: () => {
        toast.success(`Deleted folder "${folder.name}"`);
        onOpenChange(false);
        onDeleted?.();
      },
      onError: (err) =>
        toast.error("Delete failed", { description: err.message }),
    });
  };

  return (
    <Dialog
      open={!!folder}
      onOpenChange={(o) => {
        if (!del.isPending) onOpenChange(o);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Delete folder?</DialogTitle>
          <DialogDescription>
            This permanently deletes{" "}
            <span className="font-semibold text-foreground">"{folder?.name}"</span>
            {fileCount > 0 && (
              <>
                {" "}and the{" "}
                <span className="font-semibold text-foreground">
                  {fileCount} {fileCount === 1 ? "file" : "files"}
                </span>{" "}
                inside it (and any nested subfolders). This cannot be undone.
              </>
            )}
            {fileCount === 0 && " (no files inside)."}
          </DialogDescription>
        </DialogHeader>

        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            onClick={() => onOpenChange(false)}
            disabled={del.isPending}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={onConfirm}
            disabled={del.isPending}
          >
            {del.isPending ? "Deleting…" : "Delete folder"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
