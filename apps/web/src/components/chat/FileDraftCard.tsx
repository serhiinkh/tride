import { Loader2 } from "lucide-react";
import { type FormEvent, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useCreateDraftedFile } from "@/hooks/useChats";
import { useFolders } from "@/hooks/useFolders";
import type { FileDraft } from "@/lib/api";
import { folderLabel } from "@/lib/folderLabel";

const ROOT_VALUE = "__root__";

/** A new file the chat prepared. Nothing is saved until the person creates it here. */
export function FileDraftCard({
  projectId,
  chatId,
  messageId,
  eventId,
  draft,
}: {
  projectId: string;
  chatId: string;
  messageId: string;
  eventId: string;
  draft: FileDraft;
}) {
  const id = useId();
  const folders = useFolders(projectId);
  const create = useCreateDraftedFile(projectId, chatId, messageId);
  const [filename, setFilename] = useState(draft.filename);
  const [folder, setFolder] = useState(draft.folder_id ?? ROOT_VALUE);
  const [error, setError] = useState<string | null>(null);

  const options = useMemo(
    () =>
      (folders.data ?? [])
        .filter((f) => !f.archived_at)
        .sort((a, b) => a.display_path.localeCompare(b.display_path)),
    [folders.data],
  );
  const name = filename.trim();

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!/\.(md|txt)$/i.test(name)) {
      setError("The name must end in .md or .txt");
      return;
    }
    setError(null);
    create.mutate(
      { eventId, filename: name, folderId: folder === ROOT_VALUE ? null : folder },
      {
        onSuccess: () => toast.success("File created"),
        onError: (err) => {
          if (err.status === 409 || err.status === 422) setError(err.detail());
          else {
            if (err.status === 404) void folders.refetch();
            toast.error("Could not create the file", { description: err.detail() });
          }
        },
      },
    );
  };

  if (draft.created_file_id) {
    return (
      <Card className="p-0" role="group" aria-label={`New file ${draft.filename}`}>
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <Link
            to={`/projects/${projectId}/files/${draft.created_file_id}`}
            className="min-w-0 break-words text-sm font-medium underline-offset-4 hover:underline"
          >
            {draft.filename}
          </Link>
          <span className="text-sm text-muted-foreground">Created</span>
        </div>
      </Card>
    );
  }

  return (
    <Card className="overflow-hidden p-0" role="group" aria-label={`New file ${draft.filename}`}>
      <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3 px-4 py-3">
        <div className="flex min-w-0 flex-1 basis-48 flex-col gap-1.5">
          <Label htmlFor={`${id}-name`}>New file</Label>
          <Input
            id={`${id}-name`}
            value={filename}
            maxLength={512}
            onChange={(e) => {
              setFilename(e.target.value);
              setError(null);
            }}
            disabled={create.isPending}
            aria-invalid={!!error}
            aria-describedby={error ? `${id}-error` : undefined}
          />
        </div>
        <div className="flex min-w-0 flex-1 basis-40 flex-col gap-1.5">
          <Label htmlFor={`${id}-folder`}>Folder</Label>
          <Select
            value={folder}
            onValueChange={(value) => {
              setFolder(value);
              setError(null);
            }}
            disabled={create.isPending}
          >
            <SelectTrigger id={`${id}-folder`} className="w-full">
              <SelectValue placeholder="Choose a folder" />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectItem value={ROOT_VALUE}>Project root</SelectItem>
                {options.map((f) => (
                  <SelectItem key={f.id} value={f.id}>
                    {folderLabel(f)}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
        </div>
        <Button type="submit" disabled={!name || create.isPending}>
          {create.isPending && <Loader2 data-icon="inline-start" className="animate-spin" />}
          Create
        </Button>
        {error && (
          <p id={`${id}-error`} role="alert" className="basis-full text-xs text-destructive">
            {error}
          </p>
        )}
      </form>
      {/* As plain text, so the person sees exactly what will be saved. */}
      <pre
        tabIndex={0}
        aria-label="File text"
        className="max-h-96 overflow-y-auto whitespace-pre-wrap break-words border-t px-4 py-3 font-mono text-xs scrollbar-thin"
      >
        {draft.content}
      </pre>
    </Card>
  );
}
