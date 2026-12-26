import type { ProjectFile, SuggestedUpdate, SuggestedUpdatePreview } from "@/lib/api";

export type SuggestionGroup = {
  fileId: string;
  filename: string;
  /** Without slashes at the ends. Empty at the top level. */
  folder: string;
  items: SuggestedUpdate[];
};

/** Suggestions by file, in the order they are listed. Older ones come first within a file. */
export function groupByFile(
  updates: SuggestedUpdate[],
  files: Pick<ProjectFile, "id" | "filename" | "folder_display_path">[],
): SuggestionGroup[] {
  const filesById = new Map(files.map((file) => [file.id, file]));
  const groups = new Map<string, SuggestionGroup>();
  for (const item of updates) {
    const file = filesById.get(item.target_file_id);
    const group = groups.get(item.target_file_id) ?? {
      fileId: item.target_file_id,
      filename: file?.filename ?? "File",
      folder: (file?.folder_display_path ?? "").replace(/^\/+|\/+$/g, ""),
      items: [],
    };
    group.items.push(item);
    groups.set(item.target_file_id, group);
  }
  for (const group of groups.values()) {
    group.items.sort((left, right) => left.created_at.localeCompare(right.created_at));
  }
  return [...groups.values()].sort(
    (left, right) =>
      left.folder.localeCompare(right.folder) || left.filename.localeCompare(right.filename),
  );
}

/** The new or the old text of a change, without diff marks. Parts from different places
 *  are separated by an empty line. */
export function changedText(patch: string | null, side: "old" | "new"): string {
  const mark = side === "new" ? "+" : "-";
  const other = side === "new" ? "-" : "+";
  const parts: string[][] = [];
  let part: string[] | null = null;
  let inHunk = false;
  for (const line of (patch ?? "").split("\n")) {
    if (line.startsWith("@@")) inHunk = true;
    if (inHunk && line.startsWith(mark)) {
      if (!part) parts.push((part = []));
      part.push(line.slice(1));
    } else if (!line.startsWith(other) && !line.startsWith("\\")) {
      part = null;
    }
  }
  return parts.map((lines) => lines.join("\n")).join("\n\n");
}

/** The lines of `before` and `after` between their common start and end. */
export function changedLines(before: string, after: string): { before: string; after: string } {
  const old = before.split("\n");
  const next = after.split("\n");
  let start = 0;
  while (start < Math.min(old.length, next.length) && old[start] === next[start]) start++;
  let end = 0;
  while (
    end < Math.min(old.length, next.length) - start &&
    old[old.length - 1 - end] === next[next.length - 1 - end]
  ) {
    end++;
  }
  return {
    before: old.slice(start, old.length - end).join("\n").trim(),
    after: next.slice(start, next.length - end).join("\n").trim(),
  };
}

const MAX_QUOTED_CHARS = 600;

function quoted(label: string, text: string | null | undefined): string {
  if (!text?.trim()) return "";
  const short =
    text.length > MAX_QUOTED_CHARS ? `${text.slice(0, MAX_QUOTED_CHARS).trimEnd()}…` : text;
  return `\n\n${label}:\n${short.trim().split("\n").map((line) => `> ${line}`).join("\n")}`;
}

/** The first message of a chat about a suggestion. It names the title, because the
 *  assistant looks suggestions up by it. */
export function chatQuestion(
  item: Pick<SuggestedUpdate, "title" | "patch" | "reason">,
  filename: string,
  preview: SuggestedUpdatePreview | undefined,
): string {
  const conflict = preview?.state === "conflict";
  const texts =
    preview?.before != null && preview.after != null
      ? changedLines(preview.before, preview.after)
      : { before: changedText(item.patch, "old"), after: changedText(item.patch, "new") };
  // In a conflict without the saved version, the old text of the patch is not in the file.
  const inFile = conflict && preview?.after == null ? "" : texts.before;
  const details =
    quoted(preview?.before != null ? "In the file now" : "Text to replace", inFile) +
    quoted("Suggested", texts.after) +
    quoted("Reason given", item.reason);
  const subject = `the suggestion "${item.title}" for ${filename}`;
  return conflict
    ? `Help me resolve ${subject}. The same lines changed after it was made.${details}\n\nCheck our documents to find out which text is right, and prepare a new version. If it is not clear, ask me first.`
    : `Tell me about ${subject}.${details}\n\nCheck it against our other documents. Is it right?`;
}

/** What to show after this one was decided: the next in the list, else the one before. */
export function neighbourId(ordered: SuggestedUpdate[], decidedId: string): string | null {
  const index = ordered.findIndex((item) => item.id === decidedId);
  if (index === -1) return null;
  return (ordered[index + 1] ?? ordered[index - 1])?.id ?? null;
}
