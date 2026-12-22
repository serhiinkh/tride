import { ArrowLeft, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useBlocker } from "react-router-dom";
import { toast } from "sonner";

import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useFileText, useUpdateFileText } from "@/hooks/useFiles";
import { type ApiError, type ProjectFile } from "@/lib/api";

type Props = {
  projectId: string;
  file: ProjectFile;
  onBack: () => void;
};

export function SimpleTextFileEditor({ projectId, file, onBack }: Props) {
  const text = useFileText(projectId, file.id, true);
  const updateText = useUpdateFileText(projectId, file.id);
  const [content, setContent] = useState("");
  const [savedContent, setSavedContent] = useState("");
  const [savedSha, setSavedSha] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [historyOpen, setHistoryOpen] = useState(false);

  useEffect(() => {
    if (!text.data) return;
    setContent(text.data.content);
    setSavedContent(text.data.content);
    setSavedSha(text.data.sha256);
  }, [text.data?.sha256]);

  const isDirty = content !== savedContent;
  const saveHint = isMacLike() ? "⌘S to save" : "Ctrl+S to save";

  // Covers links, the browser's Back button and navigation from code. Leaving the
  // site or closing the tab is covered by `beforeunload` below.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      isDirty && currentLocation.pathname !== nextLocation.pathname,
  );

  const save = (afterSave?: () => void) => {
    if (!savedSha || !isDirty) {
      afterSave?.();
      return;
    }
    updateText.mutate(
      { content, expected_sha256: savedSha, reason: reason.trim() || undefined },
      {
        onSuccess: (updatedFile) => {
          setSavedContent(content);
          setSavedSha(updatedFile.sha256);
          setReason("");
          toast.success(`Saved "${file.filename}"`);
          afterSave?.();
        },
        onError: (err: ApiError) => {
          const title =
            err.status === 409 ? "File changed on the server" : "Failed to save";
          toast.error(title, { description: err.detail() });
        },
      },
    );
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "s") {
        return;
      }
      event.preventDefault();
      save();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [content, isDirty, savedSha, reason]);

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!isDirty) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [isDirty]);

  return (
    <>
      <section className="flex flex-col gap-3">
        <div className="flex min-h-9 flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={onBack}
              disabled={updateText.isPending}
              className="size-8 shrink-0 text-muted-foreground"
              aria-label="Back"
              title="Back"
            >
              <ArrowLeft className="size-4" />
            </Button>
            <div className="flex min-w-0 items-center gap-2">
              <h1 className="truncate text-lg font-semibold tracking-tight">
                {file.filename}
              </h1>
              {isDirty && (
                <Badge variant="secondary" className="shrink-0">
                  Unsaved · {saveHint}
                </Badge>
              )}
            </div>
          </div>
          <div className="flex flex-1 items-center justify-end gap-2">
            {isDirty && (
              <>
                <Input
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  maxLength={2000}
                  aria-label="Reason for this change (optional)"
                  placeholder="Reason (optional)"
                  className="h-8 max-w-72"
                />
                <Button
                  type="button"
                  size="sm"
                  className="h-8"
                  disabled={updateText.isPending || !savedSha}
                  onClick={() => save()}
                >
                  {updateText.isPending && (
                    <Loader2 data-icon="inline-start" className="animate-spin" />
                  )}
                  Save
                </Button>
              </>
            )}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8"
              onClick={() => setHistoryOpen(true)}
            >
              History
            </Button>
          </div>
        </div>

        {text.isLoading ? (
          <Card className="flex min-h-[30rem] items-center justify-center text-sm text-muted-foreground">
            <Loader2 className="mr-2 size-4 animate-spin" />
            Loading file
          </Card>
        ) : text.isError ? (
          <Card className="border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
            {text.error.detail()}
          </Card>
        ) : (
          <Textarea
            value={content}
            onChange={(event) => setContent(event.target.value)}
            spellCheck={false}
            className="scrollbar-thin scrollbar-stable h-[70vh] min-h-[24rem] max-h-[42rem] max-w-prose resize-none font-mono text-sm leading-6"
          />
        )}
      </section>

      {historyOpen && (
        <FileHistoryDialog
          projectId={projectId}
          fileId={file.id}
          filename={file.filename}
          hasUnsavedChanges={isDirty}
          onClose={() => setHistoryOpen(false)}
        />
      )}

      <Dialog
        open={blocker.state === "blocked"}
        onOpenChange={(open) => !open && blocker.reset?.()}
      >
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Unsaved changes</DialogTitle>
            <DialogDescription>
              Save your changes before leaving, or discard them and continue.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="mt-2">
            <Button
              type="button"
              variant="ghost"
              onClick={() => blocker.reset?.()}
              disabled={updateText.isPending}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="outline"
              onClick={() => blocker.proceed?.()}
              disabled={updateText.isPending}
            >
              Discard
            </Button>
            <Button
              type="button"
              onClick={() => save(() => blocker.proceed?.())}
              disabled={
                text.isLoading || updateText.isPending || !savedSha || !isDirty
              }
              className="gap-1.5"
            >
              {updateText.isPending && (
                <Loader2 className="size-3.5 animate-spin" />
              )}
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function isMacLike(): boolean {
  if (typeof navigator === "undefined") return true;
  return /Mac|iPhone|iPad|iPod/.test(navigator.platform);
}
