import { ChevronRight } from "lucide-react";

import { AssistantMarkdown } from "@/components/chat/AssistantMarkdown";
import type { Citation, ToolResultItem } from "@/lib/api";
import {
  chatActivityRows,
  chatActivitySummary,
  chatProgressLabel,
  groupActionResults,
  type ChatActivityItem,
  type ChatSourceFile,
} from "@/lib/chat-progress";

export type ToolStripItem = ChatActivityItem;
type SourceClick = (source: Citation, truncated: boolean) => void;
type Props = {
  items: ToolStripItem[];
  isStreaming?: boolean;
  isStopped?: boolean;
  hasText?: boolean;
  files?: readonly ChatSourceFile[];
  onSourceClick?: SourceClick;
};

/** A collapsed timeline of reported actions and their saved result snapshots. */
export function ToolCallStrip({ items, isStreaming = false, isStopped = false, hasText = false, files, onSourceClick }: Props) {
  // Once the answer is being written, it shows the progress itself.
  const isWorking = isStreaming && !hasText;
  const { label, more } = isWorking
    ? { label: chatProgressLabel(items), more: 0 }
    : isStopped
      ? { label: "Stopped", more: 0 }
      : chatActivitySummary(items);
  const thoughts = items.filter((item) => item.name === "thought" && item.summary);
  const actions = chatActivityRows(items.filter((item) => item.name !== "thought"), isStreaming, files);
  const heading = (
    <>
      <span className={isWorking ? "text-shimmer" : undefined}>{label}</span>
      {more > 0 && <span className="tabular-nums">+{more}</span>}
    </>
  );
  if (!actions.length && !thoughts.length) {
    return isWorking || isStopped ? <div role="status" className="px-1 text-sm text-muted-foreground">{heading}</div> : null;
  }

  return (
    <details key={isStreaming ? "running" : "completed"} className="group/activity px-1 text-[13px] leading-5 text-muted-foreground">
      <summary
        aria-label={more > 0 ? `${label}, and ${more} more` : label}
        aria-live={isStreaming ? "polite" : undefined}
        aria-atomic={isStreaming ? true : undefined}
        className="flex w-fit cursor-pointer list-none items-center gap-1.5 rounded-sm text-left text-sm transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden"
      >
        {heading}
        <ChevronRight aria-hidden="true" className="size-3.5 shrink-0 transition-transform group-open/activity:rotate-90" />
      </summary>
      {thoughts.length > 0 && (
        <section aria-label="Reasoning summary" className="mt-3 space-y-2">
          <p className="font-medium text-foreground">Reasoning summary</p>
          {thoughts.map((thought) => (
            <AssistantMarkdown key={thought.id} content={thought.summary!} citations={[]} variant="activity" />
          ))}
        </section>
      )}
      {thoughts.length > 0 && actions.length > 0 && (
        <p className="mt-4 border-t border-border pt-3 font-medium text-foreground">Actions</p>
      )}
      <ol aria-label="Chat activity" className="mt-2 space-y-3 border-l border-border py-1 pl-4">
        {actions.map((action) => (
          <li key={action.id}>
            <details className="group/action">
              <summary className="flex w-fit cursor-pointer list-none items-center gap-1.5 rounded-sm hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
                <span
                  className={
                    action.status === "failed" ? "text-destructive" : action.status === "running" ? "text-shimmer" : undefined
                  }
                >{action.label}</span>
                <ChevronRight aria-hidden="true" className="size-3 shrink-0 transition-transform group-open/action:rotate-90" />
              </summary>
              <div className="mt-2 space-y-2 border-l border-border pl-4">
                {action.result ? (
                  <>
                    {action.result.items.length > 0 ? (
                      <ul className="space-y-2">
                        {groupActionResults(action.result.items).map((group) => (
                          <li key={group.key}>
                            {group.kind === "file" ? (
                              <details className="group/file">
                                <summary className="flex w-fit cursor-pointer list-none items-start gap-1.5 rounded-sm hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
                                  <span className="min-w-0 break-words font-medium text-foreground">
                                    {group.filename}
                                    {group.path && group.path !== "/" && <span className="block font-normal text-muted-foreground">{group.path}</span>}
                                  </span>
                                  <ChevronRight aria-hidden="true" className="mt-0.5 size-3 shrink-0 transition-transform group-open/file:rotate-90" />
                                </summary>
                                <ul aria-label={`Sections from ${group.filename}`} className="mt-2 space-y-2">
                                  {group.passages.map((passage, index) => (
                                    <li key={`${passage.source!.chunk_id}:${index}`}>
                                      <ResultPreview
                                        item={passage}
                                        passageLabel={passage.source!.page_no != null ? `Page ${passage.source!.page_no}` : `Section ${index + 1}`}
                                        onSourceClick={onSourceClick}
                                      />
                                    </li>
                                  ))}
                                </ul>
                              </details>
                            ) : <ResultPreview item={group.item} onSourceClick={onSourceClick} />}
                          </li>
                        ))}
                      </ul>
                    ) : <p>No results</p>}
                    {action.result.total > action.result.items.length && (
                      <p>Showing {action.result.items.length} of {action.result.total} results</p>
                    )}
                  </>
                ) : (
                  <>
                    {action.filename && <p className="break-words">{action.filename}</p>}
                    <p>{action.status === "running" ? "Waiting for results" : action.status === "completed" ? "Results weren’t saved." : "No results available."}</p>
                  </>
                )}
              </div>
            </details>
          </li>
        ))}
      </ol>
    </details>
  );
}

function ResultPreview({ item, onSourceClick, passageLabel }: { item: ToolResultItem; onSourceClick?: SourceClick; passageLabel?: string }) {
  const source = item.source;
  const content = (
    <>
      <span className="block break-words font-medium text-foreground">
        {passageLabel ?? item.title}{!passageLabel && source?.page_no != null && <span className="font-normal text-muted-foreground"> · Page {source.page_no}</span>}
      </span>
      {!passageLabel && item.path && item.path !== "/" && <span className="block break-words text-muted-foreground">{item.path}</span>}
      {item.excerpt && <span className="mt-1 block line-clamp-3 whitespace-pre-wrap break-words leading-relaxed text-muted-foreground">{item.excerpt}</span>}
    </>
  );
  return source && onSourceClick ? (
    <button
      type="button"
      onClick={() => onSourceClick(source, item.source_truncated)}
      aria-label={`Open source: ${item.title}${source.page_no != null ? `, page ${source.page_no}` : ""}`}
      className="block w-full rounded-md border border-border px-3 py-2 text-left transition-colors hover:bg-muted/40 focus-visible:outline-2 focus-visible:outline-ring"
    >
      {content}
    </button>
  ) : <div className="rounded-md border border-border px-3 py-2">{content}</div>;
}
