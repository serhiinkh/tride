import { useState } from "react";
import { toast } from "sonner";

import { HelpTooltip } from "@/components/HelpTooltip";
import { ReasonDialog } from "@/components/files/ReasonDialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useFileNotes, useRemoveFileNote } from "@/hooks/useFileNotes";
import type { FileNote } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

/** Corrections to a file that Tride cannot edit. */
export function FileNotes({ projectId, fileId }: { projectId: string; fileId: string }) {
  const notes = useFileNotes(projectId, fileId);
  const remove = useRemoveFileNote(projectId, fileId);
  const [removing, setRemoving] = useState<FileNote | null>(null);

  if (notes.isError) {
    return <p className="text-sm text-destructive">Could not load the notes on this file.</p>;
  }
  if (!notes.data?.length) return null;

  const onRemove = (note: FileNote, reason?: string) =>
    remove.mutate(
      { noteId: note.id, reason },
      {
        onSuccess: () => {
          setRemoving(null);
          toast.success("Note removed");
        },
        onError: (error) =>
          toast.error("Could not remove the note", { description: error.detail() }),
      },
    );

  return (
    <Card className="p-0 text-sm">
      <div className="mt-4 flex h-5 items-center gap-1 px-4">
        <h2 className="font-semibold">Notes</h2>
        <HelpTooltip
          label="About notes"
          text="Notes correct or add to this file. Chat and agents always see them with it. A new version of the file removes its notes."
        />
      </div>
      <ul className="divide-y">
        {notes.data.map((note) => (
          <li key={note.id} className="flex flex-col items-start gap-3 px-4 py-3 last:pb-4">
            <div className="w-full min-w-0">
              <h3 className="break-words font-medium">{note.title}</h3>
              <p className="mt-1 whitespace-pre-wrap break-words">
                {note.new_text || "This text no longer applies."}
              </p>
              {note.old_text && (
                <p className="mt-1 whitespace-pre-wrap break-words text-muted-foreground">
                  In the file: {note.old_text}
                </p>
              )}
              {note.reason && (
                <p className="mt-1 break-words text-muted-foreground">Reason: {note.reason}</p>
              )}
              <p className="mt-2 text-xs text-muted-foreground">
                {note.created_by_name && `${note.created_by_name} · `}
                <time dateTime={note.created_at} title={new Date(note.created_at).toLocaleString()}>
                  {formatRelative(note.created_at)}
                </time>
              </p>
              {note.file_changed_since && (
                <p className="mt-2 text-xs">
                  Written for an earlier version of the file. Remove the note if the file is right
                  now.
                </p>
              )}
            </div>
            <Button
              variant="outline"
              size="sm"
              className="h-8 shrink-0"
              aria-label={`Remove note: ${note.title}`}
              onClick={() => setRemoving(note)}
            >
              Remove
            </Button>
          </li>
        ))}
      </ul>
      {removing && (
        <ReasonDialog
          title="Remove this note?"
          description={removing.title}
          confirmLabel="Remove"
          isPending={remove.isPending}
          onConfirm={(reason) => onRemove(removing, reason)}
          onClose={() => setRemoving(null)}
        />
      )}
    </Card>
  );
}
