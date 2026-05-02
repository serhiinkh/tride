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
import { useDeleteProject } from "@/hooks/useProjects";
import type { Project } from "@/lib/api";

type Props = {
  project: Project;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Called after a successful delete (e.g. to navigate away from the project page). */
  onDeleted?: () => void;
};

export function DeleteProjectDialog({ project, open, onOpenChange, onDeleted }: Props) {
  const deleteProject = useDeleteProject();

  const onConfirm = () =>
    deleteProject.mutate(project.id, {
      onSuccess: () => {
        toast.success(`Deleted project "${project.name}"`);
        onOpenChange(false);
        onDeleted?.();
      },
      onError: (err) => {
        toast.error("Failed to delete project", { description: err.message });
      },
    });

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!deleteProject.isPending) onOpenChange(o);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Delete project?</DialogTitle>
          <DialogDescription>
            This will permanently delete{" "}
            <span className="font-semibold text-foreground">"{project.name}"</span>{" "}
            along with all its files, attachments, and chunks. This action
            cannot be undone.
          </DialogDescription>
        </DialogHeader>

        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            onClick={() => onOpenChange(false)}
            disabled={deleteProject.isPending}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            onClick={onConfirm}
            disabled={deleteProject.isPending}
          >
            {deleteProject.isPending ? "Deleting…" : "Delete project"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
