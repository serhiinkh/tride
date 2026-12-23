import { ArrowLeft, Loader2 } from "lucide-react";
import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { useBlocker } from "react-router-dom";
import { toast } from "sonner";

import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import type { MarkdownEditorHandle } from "@/components/files/MarkdownEditor";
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
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { useFileText, useUpdateFileText } from "@/hooks/useFiles";
import { type ApiError, type ProjectFile } from "@/lib/api";

// Large, so it loads only when a Markdown file is opened.
const MarkdownEditor = lazy(() => import("@/components/files/MarkdownEditor"));

// Longer files take seconds to format, so they open as plain text.
const MAX_FORMATTED_CHARS = 100_000;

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
  const isMarkdown = file.filename.toLowerCase().endsWith(".md");
  const [view, setView] = useState<"formatted" | "markdown">("formatted");
  const formatted = isMarkdown && view === "formatted";
  // Remounts the formatted editor when other text is loaded.
  const [loadCount, setLoadCount] = useState(0);
  const editor = useRef<MarkdownEditorHandle>(null);

  const isDirty = content !== savedContent;
  // The formatted editor reports typing with a short delay, so ask it.
  const currentContent = () =>
    formatted && editor.current ? editor.current.read() : content;
  const hasUnsavedEdits = () => currentContent() !== savedContent;

  useEffect(() => {
    // Our own save comes back as new data. Loading it would drop newer typing.
    if (!text.data || text.data.sha256 === savedSha) return;
    // Keep edits when somebody else changed the file. Saving reports the conflict.
    if (savedSha && hasUnsavedEdits()) return;
    setContent(text.data.content);
    setSavedContent(text.data.content);
    setSavedSha(text.data.sha256);
    setLoadCount((count) => count + 1);
    if (text.data.content.length > MAX_FORMATTED_CHARS) setView("markdown");
  }, [text.data?.sha256]);

  const switchView = (next: string) => {
    setContent(currentContent());
    setView(next as typeof view);
  };

  const formattingFailed = () => {
    setView("markdown");
    toast.error("Could not open the formatted view", {
      description: "You can still edit the file as Markdown.",
    });
  };

  const saveHint = isMacLike() ? "⌘S to save" : "Ctrl+S to save";

  // Covers links, the browser's Back button and navigation from code. Leaving the
  // site or closing the tab is covered by `beforeunload` below.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      currentLocation.pathname !== nextLocation.pathname && hasUnsavedEdits(),
  );

  const save = (afterSave?: () => void) => {
    if (updateText.isPending) return;
    const content = currentContent();
    if (!savedSha || content === savedContent) {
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
  });

  useEffect(() => {
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      if (!hasUnsavedEdits()) return;
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  });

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
          <div className="flex flex-1 flex-wrap items-center justify-end gap-2">
            {isDirty && (
              <>
                <Input
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  maxLength={2000}
                  aria-label="Reason for this change (optional)"
                  placeholder="Reason (optional)"
                  className="h-8 min-w-32 max-w-72 flex-1"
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
            {isMarkdown && (
              <Tabs value={view} onValueChange={switchView}>
                <TabsList aria-label="Editor view" className="h-8">
                  <TabsTrigger value="formatted" className="py-0.5">
                    Formatted
                  </TabsTrigger>
                  <TabsTrigger value="markdown" className="py-0.5">
                    Markdown
                  </TabsTrigger>
                </TabsList>
              </Tabs>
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
          <LoadingFile />
        ) : text.isError ? (
          <Card className="border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
            {text.error.detail()}
          </Card>
        ) : formatted ? (
          // `loadCount` is 0 until the text is in state.
          loadCount > 0 && (
            <Suspense fallback={<LoadingFile />}>
              <MarkdownEditor
                key={loadCount}
                ref={editor}
                initialMarkdown={content}
                label={file.filename}
                onChange={setContent}
                onError={formattingFailed}
              />
            </Suspense>
          )
        ) : (
          <Textarea
            value={content.replaceAll("\r\n", "\n")}
            onChange={(event) => {
              // A text box drops Windows line endings, which would change every line.
              const value = event.target.value;
              setContent(savedContent.includes("\r\n") ? value.replaceAll("\n", "\r\n") : value);
            }}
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
                text.isLoading || updateText.isPending || !savedSha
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

function LoadingFile() {
  return (
    <Card className="flex min-h-[30rem] items-center justify-center text-sm text-muted-foreground">
      <Loader2 className="mr-2 size-4 animate-spin" />
      Loading file
    </Card>
  );
}

function isMacLike(): boolean {
  if (typeof navigator === "undefined") return true;
  return /Mac|iPhone|iPad|iPod/.test(navigator.platform);
}
