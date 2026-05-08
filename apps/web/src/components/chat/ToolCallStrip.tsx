import {
  FileSearch,
  FileText,
  Folder,
  Loader2,
  Search,
  Wrench,
} from "lucide-react";

import { cn } from "@/lib/utils";

/** A row in the strip. `summary === null` means the tool is still
 *  running (the matching `tool_result` SSE event hasn't arrived yet). */
export type ToolStripItem = {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  summary: string | null;
};

type Props = {
  items: ToolStripItem[];
};

/**
 * Compact horizontal strip of agent activity rendered above the
 * assistant bubble. One pill per tool call, in chronological order.
 * Pills show:
 *   - tool icon + tool-specific in-flight label (e.g. `Searching: "auth"`)
 *   - spinner while running
 *   - one-line summary once the result arrives ("8 results")
 */
export function ToolCallStrip({ items }: Props) {
  if (items.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {items.map((it) => (
        <ToolPill key={it.id} item={it} />
      ))}
    </div>
  );
}

function ToolPill({ item }: { item: ToolStripItem }) {
  const Icon = ICON_FOR[item.name] ?? Wrench;
  const inFlight = item.summary === null;
  return (
    <div
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border border-border bg-muted/40 px-2.5 py-0.5 text-xs",
        inFlight ? "text-muted-foreground" : "text-foreground/80",
      )}
      title={`${item.name}(${JSON.stringify(item.arguments)})`}
    >
      <Icon className="size-3" />
      <span className="truncate max-w-[36ch]">
        {inFlight ? inFlightLabel(item) : item.summary}
      </span>
      {inFlight && <Loader2 className="size-3 animate-spin" />}
    </div>
  );
}

const ICON_FOR: Record<string, typeof Search> = {
  search: Search,
  list_folders: Folder,
  list_files: FileSearch,
  get_file_chunks: FileText,
};

/** Human label shown while a tool is still in flight. Uses the call's
 *  arguments where they're meaningful (the search query, the folder
 *  filter), falling back to the tool name. */
function inFlightLabel(item: ToolStripItem): string {
  switch (item.name) {
    case "search": {
      const q = String(item.arguments.query ?? "").trim();
      return q ? `Searching: ${q}` : "Searching";
    }
    case "list_folders":
      return "Listing folders";
    case "list_files": {
      const label = item.arguments.label;
      const folder = item.arguments.folder_id;
      if (typeof label === "string" && label) return `Listing ${label}`;
      if (typeof folder === "string" && folder) return "Listing folder";
      return "Listing files";
    }
    case "get_file_chunks":
      return "Reading file";
    default:
      return item.name;
  }
}
