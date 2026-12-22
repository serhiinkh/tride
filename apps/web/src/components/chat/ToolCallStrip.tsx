import { ChevronRight, Loader2 } from "lucide-react";

import { AssistantMarkdown } from "@/components/chat/AssistantMarkdown";
import type { Citation, ToolResultItem } from "@/lib/api";
import {
  chatActivityRows,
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
  const label = isStreaming ? chatProgressLabel(items, hasText) : isStopped ? "Stopped" : "Completed";
  const thoughts = items.filter((item) => item.name === "thought" && item.summary);
  const actions = chatActivityRows(items.filter((item) => item.name !== "thought"), isStreaming, files);
  const heading = (
    <span className="inline-flex items-center gap-1.5">
      {isStreaming && <Loader2 aria-hidden="true" className="size-3 animate-spin motion-reduce:animate-none" />}
      {label}
    </span>
  );
  if (!actions.length && !thoughts.length) {
    return isStreaming || isStopped ? <div role="status" className="text-xs text-muted-foreground">{heading}</div> : null;
  }

  return (
    <details key={isStreaming ? "running" : "completed"} className="group/activity text-xs text-muted-foreground">
      <summary
        aria-label={label}
        aria-live={isStreaming ? "polite" : undefined}
        aria-atomic={isStreaming ? true : undefined}
        className="flex w-fit cursor-pointer list-none items-center gap-1.5 rounded-sm transition-colors hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden"
      >
        <ChevronRight aria-hidden="true" className="size-3 shrink-0 transition-transform group-open/activity:rotate-90" />
        {heading}
      </summary>
      {thoughts.length > 0 && (
        <section aria-label="Reasoning summary" className="mt-3 space-y-2 pl-4">
          <p className="font-medium text-foreground">Reasoning summary</p>
          {thoughts.map((thought) => (
            <AssistantMarkdown key={thought.id} content={thought.summary!} citations={[]} variant="activity" />
          ))}
        </section>
      )}
      {thoughts.length > 0 && actions.length > 0 && (
        <p className="ml-4 mt-4 border-t border-border pt-3 font-medium text-foreground">Actions</p>
      )}
      <ol aria-label="Chat activity" className="ml-1.5 mt-2 space-y-3 border-l border-border py-1 pl-4">
        {actions.map((action) => (
          <li key={action.id}>
            <details className="group/action">
              <summary className="flex w-fit cursor-pointer list-none items-center gap-1.5 rounded-sm hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
                <ChevronRight aria-hidden="true" className="size-3 shrink-0 transition-transform group-open/action:rotate-90" />
                {action.status === "running" && (
                  <Loader2 aria-hidden="true" className="size-3 animate-spin motion-reduce:animate-none" />
                )}
                <span className={action.status === "failed" ? "text-destructive" : undefined}>{action.label}</span>
              </summary>
              <div className="ml-1.5 mt-2 space-y-2 border-l border-border pl-4">
                {action.result ? (
                  <>
                    {action.result.items.length > 0 ? (
                      <ul className="space-y-2">
                        {groupActionResults(action.result.items).map((group) => (
                          <li key={group.key}>
                            {group.kind === "file" ? (
                              <details className="group/file">
                                <summary className="flex w-fit cursor-pointer list-none items-start gap-1.5 rounded-sm hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
                                  <ChevronRight aria-hidden="true" className="mt-0.5 size-3 shrink-0 transition-transform group-open/file:rotate-90" />
                                  <span className="min-w-0 break-words font-medium text-foreground">
                                    {group.filename}
                                    {group.path && group.path !== "/" && <span className="block font-normal text-muted-foreground">{group.path}</span>}
                                  </span>
                                </summary>
                                <ul aria-label={`Passages from ${group.filename}`} className="ml-4 mt-2 space-y-2">
                                  {group.passages.map((passage, index) => (
                                    <li key={`${passage.source!.chunk_id}:${index}`}>
                                      <ResultPreview
                                        item={passage}
                                        passageLabel={passage.source!.page_no != null ? `Page ${passage.source!.page_no}` : `Passage ${index + 1}`}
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
