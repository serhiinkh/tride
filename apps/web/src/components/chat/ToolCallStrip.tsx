import {
  ChevronDown,
  ChevronUp,
  FileSearch,
  FileText,
  Folder,
  Loader2,
  Search,
  Wrench,
} from "lucide-react";
import { useState } from "react";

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
 * Agent activity above the assistant bubble. Shows ONLY the most recent
 * tool call by default — that's the "what's happening right now" signal
 * the user actually wants. Older calls collapse behind a `+N ▼`
 * affordance; clicking it expands the full chronological log so you
 * can see every search query and result the agent ran.
 */
export function ToolCallStrip({ items }: Props) {
  const [expanded, setExpanded] = useState(false);
  if (items.length === 0) return null;
  const last = items[items.length - 1];
  const hiddenCount = items.length - 1;

  if (expanded && hiddenCount > 0) {
    return (
      <div className="flex flex-col items-start gap-1 rounded-md border border-border bg-muted/20 p-2">
        {items.map((it) => (
          <ToolPill key={it.id} item={it} />
        ))}
        <button
          type="button"
          onClick={() => setExpanded(false)}
          className="inline-flex items-center gap-1 px-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
        >
          <ChevronUp className="size-3" />
          Hide log
        </button>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <ToolPill item={last} />
      {hiddenCount > 0 && (
        <button
          type="button"
          onClick={() => setExpanded(true)}
          className="inline-flex items-center gap-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
          title={`Show all ${items.length} actions`}
        >
          <span>+{hiddenCount}</span>
          <ChevronDown className="size-3" />
        </button>
      )}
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
      <span className="max-w-[48ch] truncate">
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
