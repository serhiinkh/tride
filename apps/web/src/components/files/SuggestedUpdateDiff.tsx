import { applyPatch, parsePatch } from "diff";
import { Loader2 } from "lucide-react";

import { TextDiff } from "@/components/files/TextDiff";
import { useFileText } from "@/hooks/useFiles";
import type { SuggestedUpdate } from "@/lib/api";
import { cn } from "@/lib/utils";

/** What a suggested update changes in the current file. */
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
  // The Suggestions page has the whole window. The chat card limits its own height.
  const maxHeight = split ? "max-h-[calc(100dvh-16rem)]" : "max-h-[32rem]";
  const text = useFileText(projectId, item.target_file_id, Boolean(item.patch));

  if (!item.patch) {
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
        <p className="p-3 text-sm text-muted-foreground">
          This suggested update does not include a patch.
        </p>
      </div>
    );
  }

  if (text.isLoading) {
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
        <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
          <Loader2 className="mr-2 size-4 animate-spin" />
          Loading current file
        </div>
      </div>
    );
  }

  // Distinguish the three ways patch rendering can fall back to raw text:
  //   1. We never got the current file content (loading error or non-editable).
  //   2. The patch itself is malformed (parsePatch throws — e.g. a legacy
  //      record with no line numbers in @@). The patch text is unusable.
  //   3. The patch parses but does not apply against the current file
  //      (applyPatch returns false — usually because the file drifted since
  //      the patch was created).
  // Each case gets its own banner so the reviewer knows what went wrong.
  const currentContent = text.data?.content ?? null;
  type FallbackReason = "no_content" | "malformed_patch" | "stale_patch";
  let patched: string | null = null;
  let fallbackReason: FallbackReason | null = null;
  if (currentContent == null) {
    fallbackReason = "no_content";
  } else {
    try {
      parsePatch(item.patch);
    } catch (e) {
      console.warn(
        `[SuggestedUpdates] patch for ${item.id} is not a valid unified diff:`,
        (e as Error).message,
      );
      fallbackReason = "malformed_patch";
    }
    if (fallbackReason == null) {
      try {
        const result = applyPatch(currentContent, item.patch);
        if (result === false) {
          fallbackReason = "stale_patch";
        } else {
          patched = result;
        }
      } catch (e) {
        // parsePatch passed but applyPatch threw — treat as malformed.
        console.warn(
          `[SuggestedUpdates] patch for ${item.id} did not apply:`,
          (e as Error).message,
        );
        fallbackReason = "malformed_patch";
      }
    }
  }

  if (patched == null) {
    const banner =
      fallbackReason === "no_content"
        ? "Current file content is unavailable. Showing the original patch instead."
        : fallbackReason === "malformed_patch"
          ? "This patch could not be read. Showing the original patch instead."
          : "This patch no longer matches the current file. Showing the original patch instead.";
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
        <div className="border-b bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
          {banner}
        </div>
        <pre className={cn(maxHeight, "overflow-y-auto overflow-x-hidden whitespace-pre-wrap break-words p-3 text-xs leading-relaxed")}>
          {item.patch}
        </pre>
      </div>
    );
  }

  return (
    <div className="min-w-0 flex-1 overflow-hidden" aria-label={filename}>
      <TextDiff
        before={currentContent ?? ""}
        after={patched}
        beforeTitle="Current"
        afterTitle="Suggested"
        split={split}
        className={maxHeight}
      />
    </div>
  );
}
