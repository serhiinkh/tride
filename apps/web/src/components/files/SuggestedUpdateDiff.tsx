import { Loader2 } from "lucide-react";

import { TextDiff } from "@/components/files/TextDiff";
import { useSuggestedUpdatePreview } from "@/hooks/useSuggestedUpdates";
import type { SuggestedUpdate } from "@/lib/api";
import { changedText } from "@/lib/suggestionGroups";
import { cn } from "@/lib/utils";

/** What applying a suggested update would do to the file as it is now. */
export function SuggestedUpdateDiff({
  projectId,
  item,
  filename,
  split = true,
}: {
  projectId: string;
  item: SuggestedUpdate;
  filename: string | undefined;
  /** Two columns where there is room. Turn off to always use one. */
  split?: boolean;
}) {
  const preview = useSuggestedUpdatePreview(projectId, item);
  // The Suggestions page has the whole window. The chat card limits its own height.
  const maxHeight = split ? "max-h-[calc(100dvh-16rem)]" : "max-h-[32rem]";

  if (preview.isLoading) {
    return (
      <div className="flex h-64 min-w-0 items-center justify-center text-sm text-muted-foreground">
        <Loader2 className="mr-2 size-4 animate-spin" />
        Loading change
      </div>
    );
  }

  const state = preview.data?.state;
  const { before = null, after = null } = preview.data ?? {};
  if (before !== null && after !== null) {
    if (state === "ready" && before === after) {
      return (
        <p className="p-4 text-sm text-muted-foreground">
          The file already contains this change. Apply it to close the suggestion.
        </p>
      );
    }
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
        {state === "conflict" && (
          <p className="border-b px-4 py-3 text-sm">
            These lines changed after this was suggested. Which text is right?
            {!split && " Lines with - are in the file now. Lines with + are suggested."}
          </p>
        )}
        <TextDiff
          before={before}
          after={after}
          beforeTitle={state === "conflict" ? "In the file now" : "Current"}
          afterTitle="Suggested"
          split={split}
          className={maxHeight}
        />
      </div>
    );
  }

  if (state === "conflict" || state === "read_only") {
    return (
      <div className="flex min-w-0 flex-col gap-3 p-4 text-sm" aria-label={filename}>
        {state === "conflict" ? (
          <p>
            The file changed after this was suggested, and the version it was written for is not
            saved. Compare the suggested text with the file yourself, or resolve it in chat.
          </p>
        ) : (
          <PlainText label="Text to replace" text={changedText(item.patch, "old")} />
        )}
        <PlainText label="Suggested text" text={changedText(item.patch, "new")} />
      </div>
    );
  }

  return (
    <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
      <p className="border-b bg-muted/30 px-4 py-2 text-xs text-muted-foreground">
        {state === "invalid"
          ? "This change could not be read. This is what was sent."
          : "Could not load the current file. This is what was suggested."}
      </p>
      <pre
        className={cn(
          maxHeight,
          "overflow-y-auto overflow-x-hidden whitespace-pre-wrap break-words px-4 py-3 text-xs leading-relaxed",
        )}
      >
        {item.patch}
      </pre>
    </div>
  );
}

function PlainText({ label, text }: { label: string; text: string }) {
  if (!text) return null;
  return (
    <div>
      <p className="mb-1 text-xs text-muted-foreground">{label}</p>
      <pre className="scrollbar-thin max-h-72 overflow-y-auto whitespace-pre-wrap break-words rounded-md border bg-muted/20 p-3 text-xs leading-relaxed">
        {text}
      </pre>
    </div>
  );
}
