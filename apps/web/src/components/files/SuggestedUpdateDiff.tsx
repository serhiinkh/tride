import { Loader2 } from "lucide-react";

import { TextDiff } from "@/components/files/TextDiff";
import { useSuggestedUpdatePreview } from "@/hooks/useSuggestedUpdates";
import type { SuggestedUpdate, SuggestedUpdatePreview } from "@/lib/api";
import { cn } from "@/lib/utils";

const NOTES: Record<Exclude<SuggestedUpdatePreview["state"], "ready">, string> = {
  conflict:
    "The same lines changed after this was suggested, so it cannot be applied. Ask for a new version, or dismiss it. This is what was suggested.",
  invalid: "This change could not be read. This is what was sent.",
  read_only: "This is what was suggested.",
};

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

  if (preview.data?.state === "ready") {
    const { before, after } = preview.data;
    if (before === after) {
      return (
        <p className="p-4 text-sm text-muted-foreground">
          The file already contains this change. Apply it to close the suggestion.
        </p>
      );
    }
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
        <TextDiff
          before={before ?? ""}
          after={after ?? ""}
          beforeTitle="Current"
          afterTitle="Suggested"
          split={split}
          className={maxHeight}
        />
      </div>
    );
  }

  const state = preview.data?.state;
  return (
    <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
      <p className="border-b bg-muted/30 px-4 py-2 text-xs text-muted-foreground">
        {state ? NOTES[state] : "Could not load the current file. This is what was suggested."}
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
