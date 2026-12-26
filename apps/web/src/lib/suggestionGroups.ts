import type { ProjectFile, SuggestedUpdate } from "@/lib/api";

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

/** The first message of a chat about a suggestion. It names the title, because the
 *  assistant looks suggestions up by it. */
export function chatQuestion(title: string, filename: string, conflict: boolean): string {
  const subject = `the suggestion "${title}" for ${filename}`;
  return conflict
    ? `Help me resolve ${subject}. The same lines changed since. Compare it with the current text and our documents, and prepare a new version. If it is not clear which is right, ask me first.`
    : `Tell me about ${subject}. What would it change and why? Check it against our other documents.`;
}

/** What to show after this one was decided: the next in the list, else the one before. */
export function neighbourId(ordered: SuggestedUpdate[], decidedId: string): string | null {
  const index = ordered.findIndex((item) => item.id === decidedId);
  if (index === -1) return null;
  return (ordered[index + 1] ?? ordered[index - 1])?.id ?? null;
}
