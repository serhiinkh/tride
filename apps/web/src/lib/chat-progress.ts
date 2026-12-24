import type { ToolResult, ToolResultItem } from "./api";

/** Activity events keep provider summaries separate from actual tool results. */
export type ChatActivityItem = {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  summary: string | null;
  thoughtComplete?: boolean;
  result?: ToolResult | null;
};

export type ChatSourceFile = { file_id: string; filename: string };
export type ChatActivityRow = {
  id: string;
  label: string;
  status: "running" | "completed" | "failed" | "incomplete";
  filename?: string;
  thought?: string;
  result?: ToolResult | null;
};

export function chatProgressLabel(
  items: readonly ChatActivityItem[],
  hasText: boolean,
): string {
  if (hasText) return "Writing answer";
  if (items.some((item) => item.name === "thought" && item.thoughtComplete === false)) return "Thinking";
  const active = items.findLast((item) => item.name !== "thought" && item.summary === null);
  switch (active?.name) {
    case "search":
      return "Searching files";
    case "get_file_chunks":
    case "read_file":
      return "Reading sources";
    case "propose_edit":
      return "Preparing a change";
    case "propose_file":
      return "Preparing a file";
    case "list_suggested_updates":
      return "Checking suggested updates";
    case "list_files":
    case "list_folders":
      return "Finding files";
    default:
      return "Preparing answer";
  }
}

const ACTION_LABELS: Record<string, { running: string; completed: string; failed: string }> = {
  search: { running: "Searching files", completed: "Searched files", failed: "Search failed" },
  get_file_chunks: { running: "Reading source", completed: "Read source", failed: "Source reading failed" },
  read_file: { running: "Reading file", completed: "Read file", failed: "File reading failed" },
  propose_edit: { running: "Preparing a change", completed: "Prepared a change", failed: "Change could not be prepared" },
  propose_file: { running: "Preparing a file", completed: "Prepared a file", failed: "File could not be prepared" },
  list_suggested_updates: { running: "Checking suggested updates", completed: "Checked suggested updates", failed: "Suggested updates could not be checked" },
  list_files: { running: "Finding files", completed: "Found files", failed: "File lookup failed" },
  list_folders: { running: "Finding folders", completed: "Found folders", failed: "Folder lookup failed" },
  thought: { running: "Thinking", completed: "Thought through question", failed: "Thinking failed" },
};
const FALLBACK_LABELS = {
  running: "Working on answer", completed: "Finished action", failed: "Action failed",
};

/** Preserve each reported action and its order. Never invent stages or group repeats. */
export function chatActivityRows(
  items: readonly ChatActivityItem[],
  isStreaming: boolean,
  files: readonly ChatSourceFile[] = [],
): ChatActivityRow[] {
  const filenames = new Map(files.map((file) => [file.file_id, file.filename]));
  return items.map((item) => {
    const labels = Object.hasOwn(ACTION_LABELS, item.name) ? ACTION_LABELS[item.name] : FALLBACK_LABELS;
    const failed = item.name !== "thought" && item.summary?.startsWith("error:");
    const pending = item.name === "thought" ? item.thoughtComplete === false : item.summary === null;
    const status = failed ? "failed" : pending ? (isStreaming ? "running" : "incomplete") : "completed";
    const fileId = item.arguments.file_id;
    return {
      id: item.id,
      result: item.result,
      label: status === "incomplete" ? "Action not completed" : labels[status],
      status,
      filename: item.name === "get_file_chunks" && typeof fileId === "string"
        ? filenames.get(fileId) || undefined
        : undefined,
      thought: item.name === "thought" ? item.summary || undefined : undefined,
    };
  });
}


export type ActionResultGroup =
  | { kind: "file"; key: string; filename: string; path?: string | null; passages: ToolResultItem[] }
  | { kind: "item"; key: string; item: ToolResultItem };

/** Group only passages from the same file within one action, in first-hit order. */
export function groupActionResults(items: readonly ToolResultItem[]): ActionResultGroup[] {
  const groups: ActionResultGroup[] = [];
  const files = new Map<string, Extract<ActionResultGroup, { kind: "file" }>>();
  items.forEach((item, index) => {
    if (item.kind !== "passage" || !item.source) {
      groups.push({ kind: "item", key: `item:${index}`, item });
      return;
    }
    const fileId = item.source.file_id;
    let group = files.get(fileId);
    if (!group) {
      group = { kind: "file", key: `file:${fileId}`, filename: item.source.filename,
        path: item.path, passages: [] };
      files.set(fileId, group);
      groups.push(group);
    }
    group.passages.push(item);
  });
  return groups;
}
