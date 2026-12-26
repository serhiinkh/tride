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

/** The new text of a change, without diff marks. Parts from different places are
 *  separated by an empty line. */
export function suggestedText(patch: string | null): string {
  const parts: string[][] = [];
  let part: string[] | null = null;
  let inHunk = false;
  for (const line of (patch ?? "").split("\n")) {
    if (line.startsWith("@@")) inHunk = true;
    if (inHunk && line.startsWith("+")) {
      if (!part) parts.push((part = []));
      part.push(line.slice(1));
    } else if (!line.startsWith("-") && !line.startsWith("\\")) {
      part = null;
    }
  }
  return parts.map((lines) => lines.join("\n")).join("\n\n");
}

/** What to show after this one was decided: the next in the list, else the one before. */
export function neighbourId(ordered: SuggestedUpdate[], decidedId: string): string | null {
  const index = ordered.findIndex((item) => item.id === decidedId);
  if (index === -1) return null;
  return (ordered[index + 1] ?? ordered[index - 1])?.id ?? null;
}
