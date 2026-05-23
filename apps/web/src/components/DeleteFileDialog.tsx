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
import { useDeleteFile } from "@/hooks/useFiles";
import type { ProjectFile } from "@/lib/api";

type Props = {
  projectId: string;
  file: ProjectFile;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDeleted?: () => void;
};

export function DeleteFileDialog({
  projectId,
  file,
  open,
  onOpenChange,
  onDeleted,
}: Props) {
  const deleteFile = useDeleteFile(projectId);

  const onConfirm = () =>
    deleteFile.mutate(file.id, {
      onSuccess: () => {
        toast.success(`Deleted "${file.filename}"`);
        onOpenChange(false);
        onDeleted?.();
      },
      onError: (err) => {
        toast.error("Failed to delete file", { description: err.message });
      },
    });

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!deleteFile.isPending) onOpenChange(o);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Delete file?</DialogTitle>
          <DialogDescription>
            This will permanently delete{" "}
            <span className="font-semibold text-foreground">"{file.filename}"</span>{" "}
            and all its parsed chunks. This action cannot be undone.
          </DialogDescription>
        </DialogHeader>

        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            onClick={() => onOpenChange(false)}
            disabled={deleteFile.isPending}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={onConfirm}
            disabled={deleteFile.isPending}
          >
            {deleteFile.isPending ? "Deleting…" : "Delete file"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
