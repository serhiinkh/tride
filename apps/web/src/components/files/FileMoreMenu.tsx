import { MoreVertical } from "lucide-react";
import { type ChangeEvent, useRef, useState } from "react";
import { toast } from "sonner";

import { ReasonDialog } from "@/components/files/ReasonDialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useReplaceFile } from "@/hooks/useFiles";
import type { ProjectFile } from "@/lib/api";
import { fileExtension } from "@/lib/filePreview";

/** Rare actions for an uploaded file that Tride cannot edit. */
export function FileMoreMenu({ projectId, file }: { projectId: string; file: ProjectFile }) {
  const input = useRef<HTMLInputElement>(null);
  const [picked, setPicked] = useState<File | null>(null);
  const replace = useReplaceFile(projectId, file.id);
  const extension = fileExtension(file.filename);

  const onPick = (event: ChangeEvent<HTMLInputElement>) => {
    const next = event.target.files?.[0] ?? null;
    // So that the same file can be chosen again.
    event.target.value = "";
    if (next && !next.name.toLowerCase().endsWith(extension)) {
      toast.error(`Choose a ${extension} file`);
      return;
    }
    setPicked(next);
  };

  const onConfirm = (reason?: string) =>
    picked &&
    replace.mutate(
      { file: picked, reason },
      {
        onSuccess: () => {
          setPicked(null);
          toast.success("File replaced");
        },
        onError: (error) =>
          toast.error("Could not replace the file", { description: error.detail() }),
      },
    );

  return (
    <>
      <input
        ref={input}
        type="file"
        accept={extension}
        className="hidden"
        aria-label="New version"
        onChange={onPick}
      />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="icon" className="size-8" aria-label="More actions">
            <MoreVertical className="size-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onSelect={() => input.current?.click()}>Replace file</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {picked && (
        <ReasonDialog
          title={`Replace ${file.filename}?`}
          description={`${picked.name} takes its place under the same name. Tride does not keep the old version. Notes on this file are removed.`}
          confirmLabel="Replace"
          isPending={replace.isPending}
          onConfirm={onConfirm}
          onClose={() => setPicked(null)}
        />
      )}
    </>
  );
}
