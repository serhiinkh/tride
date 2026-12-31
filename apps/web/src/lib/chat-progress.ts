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

export type ChatSourceFile = { file_id: string | null; filename: string };
export type ChatActivityRow = {
  id: string;
  label: string;
  status: "running" | "completed" | "failed" | "incomplete";
  filename?: string;
  thought?: string;
  result?: ToolResult | null;
};

/** What the assistant is doing now. Between two steps it keeps naming the last one,
 *  so the status never jumps back to a general label. */
export function chatProgressLabel(items: readonly ChatActivityItem[]): string {
  if (items.some((item) => item.name === "thought" && item.thoughtComplete === false)) return "Thinking";
  const current =
    items.findLast((item) => item.name !== "thought" && item.summary === null) ?? items.at(-1);
  switch (current?.name) {
    case "search":
      return "Searching files";
    case "search_tickets":
      return "Searching tickets";
    case "get_file_chunks":
    case "read_file":
    case "read_ticket":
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
      return "Thinking";
  }
}

const MAX_SUMMARY_ACTIONS = 5;

/** What was done, like "Searched files, read 2 sources". Repeats count as one action, and
 *  `more` is how many actions did not fit. Only steps that worked are named. */
export function chatActivitySummary(
  items: readonly ChatActivityItem[],
): { label: string; more: number } {
  const steps = items.filter((item) => item.name !== "thought");
  const done = steps.filter((item) => item.summary !== null && !item.summary.startsWith("error:"));
  const named = (...names: string[]) => done.filter((item) => names.includes(item.name));
  const sources = new Set(
    named("get_file_chunks", "read_file", "read_ticket").map((item) => item.arguments.file_id ?? item.arguments.ticket),
  ).size;
  const changes = named("propose_edit").length;
  const files = named("propose_file").length;
  const actions = [
    named("search").length > 0 && "searched files",
    named("search_tickets").length > 0 && "searched tickets",
    named("list_files", "list_folders").length > 0 && "looked through the file list",
    sources > 0 && `read ${sources} ${sources === 1 ? "source" : "sources"}`,
    named("list_suggested_updates").length > 0 && "checked suggested updates",
    changes > 0 && (changes === 1 ? "prepared a change" : `prepared ${changes} changes`),
    files > 0 && (files === 1 ? "prepared a file" : `prepared ${files} files`),
  ].filter((action) => action !== false);
  if (actions.length > 0) {
    const text = actions.slice(0, MAX_SUMMARY_ACTIONS).join(", ");
    return {
      label: text[0].toUpperCase() + text.slice(1),
      more: Math.max(0, actions.length - MAX_SUMMARY_ACTIONS),
    };
  }
  if (steps.length === 0) return { label: "Thought through the question", more: 0 };
  return { label: done.length > 0 ? "Finished" : "Steps did not finish", more: 0 };
}

const ACTION_LABELS: Record<string, { running: string; completed: string; failed: string }> = {
  search: { running: "Searching files", completed: "Searched files", failed: "Search failed" },
  search_tickets: { running: "Searching tickets", completed: "Searched tickets", failed: "Ticket search failed" },
  read_ticket: { running: "Reading ticket", completed: "Read ticket", failed: "Ticket reading failed" },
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

/** Group only passages from the same file or ticket within one action, in first-hit order. */
export function groupActionResults(items: readonly ToolResultItem[]): ActionResultGroup[] {
  const groups: ActionResultGroup[] = [];
  const files = new Map<string, Extract<ActionResultGroup, { kind: "file" }>>();
  items.forEach((item, index) => {
    if (item.kind !== "passage" || !item.source) {
      groups.push({ kind: "item", key: `item:${index}`, item });
      return;
    }
    const fileId = item.source.ticket_id ?? item.source.file_id ?? item.source.chunk_id;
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
