import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useUpdateFileMetadata } from "@/hooks/useFiles";
import { ApiError, type Folder, type ProjectFile } from "@/lib/api";

type Props = {
  projectId: string;
  file: ProjectFile | null;
  folders: Folder[];
  onOpenChange: (open: boolean) => void;
  onMoved?: (file: ProjectFile) => void;
};

const ROOT_VALUE = "__root__";

export function MoveFileDialog({
  projectId,
  file,
  folders,
  onOpenChange,
  onMoved,
}: Props) {
  const update = useUpdateFileMetadata(projectId);
  const [target, setTarget] = useState(ROOT_VALUE);
  const [error, setError] = useState<string | null>(null);

  const sortedFolders = useMemo(
    () => [...folders].sort((a, b) => a.display_path.localeCompare(b.display_path)),
    [folders],
  );

  useEffect(() => {
    if (file) {
      setTarget(file.folder_id ?? ROOT_VALUE);
      setError(null);
    }
  }, [file]);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    const folderId = target === ROOT_VALUE ? null : target;
    if ((file.folder_id ?? null) === folderId) {
      onOpenChange(false);
      return;
    }

    setError(null);
    update.mutate(
      { fileId: file.id, input: { folder_id: folderId } },
      {
        onSuccess: () => {
          onMoved?.(file);
          onOpenChange(false);
        },
        onError: (err) => {
          if (err instanceof ApiError && err.status === 404) {
            setError("That folder no longer exists");
            return;
          }
          toast.error("Move failed", { description: err.message });
        },
      },
    );
  };

  return (
    <Dialog
      open={!!file}
      onOpenChange={(open) => {
        if (!update.isPending) onOpenChange(open);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Move file</DialogTitle>
        </DialogHeader>

        <form onSubmit={submit} className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="move-file-folder">Folder</Label>
            <Select value={target} onValueChange={setTarget}>
              <SelectTrigger id="move-file-folder" aria-invalid={!!error}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value={ROOT_VALUE}>Project root</SelectItem>
                  {sortedFolders.map((folder) => (
                    <SelectItem key={folder.id} value={folder.id}>
                      {folderLabel(folder)}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
            {error && <p className="text-xs text-destructive">{error}</p>}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
              disabled={update.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={update.isPending}>
              {update.isPending ? "Moving..." : "Move"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function folderLabel(folder: Folder): string {
  return folder.display_path === "/"
    ? folder.name
    : folder.display_path.replace(/^\/|\/$/g, "");
}
