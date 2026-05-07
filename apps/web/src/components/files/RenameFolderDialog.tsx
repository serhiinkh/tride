import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useRenameFolder } from "@/hooks/useFolders";
import { ApiError, type Folder } from "@/lib/api";

type Props = {
  projectId: string;
  folder: Folder | null;
  onOpenChange: (open: boolean) => void;
};

export function RenameFolderDialog({ projectId, folder, onOpenChange }: Props) {
  const rename = useRenameFolder(projectId);
  const [name, setName] = useState(folder?.name ?? "");
  const [error, setError] = useState<string | null>(null);

  // Reset whenever the dialog reopens for a different folder.
  useEffect(() => {
    if (folder) {
      setName(folder.name);
      setError(null);
    }
  }, [folder]);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!folder) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Name cannot be empty");
      return;
    }
    if (trimmed === folder.name) {
      onOpenChange(false);
      return;
    }
    setError(null);
    rename.mutate(
      { folderId: folder.id, input: { name: trimmed } },
      {
        onSuccess: () => onOpenChange(false),
        onError: (err) => {
          if (err instanceof ApiError && err.status === 409) {
            setError("A folder with that name already exists here");
            return;
          }
          if (err instanceof ApiError && err.status === 422) {
            setError(err.detail());
            return;
          }
          toast.error("Rename failed", { description: err.message });
        },
      },
    );
  };

  return (
    <Dialog
      open={!!folder}
      onOpenChange={(o) => {
        if (!rename.isPending) onOpenChange(o);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Rename folder</DialogTitle>
        </DialogHeader>

        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="rename-folder-name">Name</Label>
            <Input
              id="rename-folder-name"
              autoFocus
              value={name}
              onChange={(e) => setName(e.target.value)}
              aria-invalid={!!error}
            />
            {error && <p className="text-xs text-destructive">{error}</p>}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
              disabled={rename.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={rename.isPending}>
              {rename.isPending ? "Saving…" : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
