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
import { useUpdateFileMetadata } from "@/hooks/useFiles";
import { ApiError, type ProjectFile } from "@/lib/api";

type Props = {
  projectId: string;
  file: ProjectFile | null;
  onOpenChange: (open: boolean) => void;
  onRenamed?: () => void;
};

export function RenameFileDialog({
  projectId,
  file,
  onOpenChange,
  onRenamed,
}: Props) {
  const update = useUpdateFileMetadata(projectId);
  const [name, setName] = useState(baseNameFor(file?.filename ?? ""));
  const [error, setError] = useState<string | null>(null);
  const extension = extensionFor(file?.filename ?? "");

  useEffect(() => {
    if (file) {
      setName(baseNameFor(file.filename));
      setError(null);
    }
  }, [file]);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Name cannot be empty");
      return;
    }
    if (trimmed.includes("/") || trimmed.includes("\\")) {
      setError("Use a file name, not a path");
      return;
    }

    const filename = `${trimmed}${extension}`;
    if (filename === file.filename) {
      onOpenChange(false);
      return;
    }

    setError(null);
    update.mutate(
      { fileId: file.id, input: { filename } },
      {
        onSuccess: () => {
          onOpenChange(false);
          onRenamed?.();
        },
        onError: (err) => {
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
      open={!!file}
      onOpenChange={(open) => {
        if (!update.isPending) onOpenChange(open);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Rename file</DialogTitle>
        </DialogHeader>

        <form onSubmit={submit} className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="rename-file-name">Name</Label>
            <div className="flex gap-2">
              <Input
                id="rename-file-name"
                autoFocus
                value={name}
                onChange={(event) => setName(event.target.value)}
                aria-invalid={!!error}
              />
              {extension && (
                <div className="flex h-9 shrink-0 items-center rounded-md border border-input bg-muted px-3 text-sm text-muted-foreground">
                  {extension}
                </div>
              )}
            </div>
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
              {update.isPending ? "Saving..." : "Save"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function baseNameFor(filename: string): string {
  const dot = filename.lastIndexOf(".");
  if (dot <= 0) return filename;
  return filename.slice(0, dot);
}

function extensionFor(filename: string): string {
  const dot = filename.lastIndexOf(".");
  if (dot <= 0) return "";
  return filename.slice(dot);
}
