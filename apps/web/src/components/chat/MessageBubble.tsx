import { Children, cloneElement, isValidElement, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import {
  ToolCallStrip,
  type ToolStripItem,
} from "@/components/chat/ToolCallStrip";
import { type ChatMessage, type Citation } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  message: ChatMessage;
  /** Called when the user clicks an inline numbered citation badge.
   *  Index is 0-based into `message.citations`. */
  onCiteClick?: (index: number) => void;
};

export function MessageBubble({ message, onCiteClick }: Props) {
  const isUser = message.role === "user";
  const citations = message.citations ?? [];
  // Persisted agent activity from the assistant message. Already-completed
  // tool calls render as static pills (`summary` is filled in).
  const toolEvents: ToolStripItem[] =
    !isUser && message.tool_events
      ? message.tool_events.map((e) => ({
          id: e.id,
          name: e.name,
          arguments: e.arguments,
          summary: e.summary,
        }))
      : [];

  return (
    <div className={cn("flex gap-3", isUser ? "flex-row-reverse" : "flex-row")}>
      <div
        className={cn(
          "flex size-8 flex-shrink-0 items-center justify-center rounded-full text-xs font-medium",
          isUser
            ? "bg-primary text-primary-foreground"
            : "bg-muted text-foreground",
        )}
      >
        {isUser ? "Y" : "T"}
      </div>
      <div className={cn("min-w-0 flex-1", isUser && "flex justify-end")}>
        <div className="inline-block max-w-full">
          {isUser ? (
            <div className="whitespace-pre-wrap break-words rounded-lg bg-muted px-3.5 py-2 text-sm text-foreground">
              {message.content}
            </div>
          ) : (
            <div className="flex flex-col gap-2">
              {toolEvents.length > 0 && <ToolCallStrip items={toolEvents} />}
              <AssistantMarkdown
                content={message.content}
                citations={citations}
                onCiteClick={onCiteClick}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * Assistant message body. Renders the LLM's text as markdown (lists, bold,
 * code, etc.) and replaces inline `[N]` citation markers with small numbered
 * badges. Within any one bracket-cluster (e.g. `[1] [2] [3]`) we dedupe by
 * `file_id` so the same file doesn't show twice in a row, but each unique
 * source still gets its own clickable number — closer to NotebookLM than the
 * full filename pills we were using before.
 */
function AssistantMarkdown({
  content,
  citations,
  onCiteClick,
}: {
  content: string;
  citations: Citation[];
  onCiteClick?: (index: number) => void;
}) {
  // Recursively walk react-markdown's children, finding string nodes and
  // splicing in citation badges where `[N]` patterns appear. We do this at
  // the React-tree level (not at the markdown source level) so the badges
  // survive all of remark's parsing — including inside lists, bold, etc.
  const transform = (children: ReactNode): ReactNode => {
    if (citations.length === 0) return children;
    return Children.map(children, (child) => {
      if (typeof child === "string") {
        return splitCitations(child, citations, onCiteClick);
      }
      if (isValidElement(child)) {
        const props = child.props as { children?: ReactNode };
        if (props.children !== undefined) {
          return cloneElement(
            child,
            child.props,
            transform(props.children),
          );
        }
      }
      return child;
    });
  };

  return (
    <div className="prose prose-sm max-w-none px-1 py-1 text-foreground prose-p:my-2 prose-ul:my-2 prose-ol:my-2 prose-li:my-0.5 prose-headings:my-2 prose-pre:my-2 prose-code:before:hidden prose-code:after:hidden prose-strong:text-foreground prose-headings:text-foreground prose-em:text-foreground prose-code:text-foreground prose-blockquote:text-foreground first:[&>:first-child]:mt-0 last:[&>:last-child]:mb-0">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          // Wrap each block-level renderer with the citation transformer so
          // any `[N]` text nodes inside it get replaced with badges.
          // Strip `node` from rest props — react-markdown passes its
          // internal AST node through, and React would otherwise forward
          // it to the DOM as `node="[object Object]"`.
          p: ({ children, node: _node, ...props }) => (
            <p {...props}>{transform(children)}</p>
          ),
          li: ({ children, node: _node, ...props }) => (
            <li {...props}>{transform(children)}</li>
          ),
          h1: ({ children, node: _node, ...props }) => (
            <h1 {...props}>{transform(children)}</h1>
          ),
          h2: ({ children, node: _node, ...props }) => (
            <h2 {...props}>{transform(children)}</h2>
          ),
          h3: ({ children, node: _node, ...props }) => (
            <h3 {...props}>{transform(children)}</h3>
          ),
          h4: ({ children, node: _node, ...props }) => (
            <h4 {...props}>{transform(children)}</h4>
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}

function splitCitations(
  text: string,
  citations: Citation[],
  onCiteClick?: (index: number) => void,
): ReactNode[] {
  // A "cluster" is one-or-more bracketed refs separated only by whitespace
  // or commas — i.e. attribution that visually belongs to the same claim.
  const clusterRe = /((?:\[[\d,\s]+\][\s,]*)+)/g;
  const parts = text.split(clusterRe);

  return parts.map((part, i) => {
    if (!/^\[/.test(part)) return part;

    // Collect every number from every bracket in the cluster, in order.
    const allRefs: number[] = [];
    for (const m of part.matchAll(/\[([\d,\s]+)\]/g)) {
      for (const tok of m[1].split(",")) {
        const n = parseInt(tok.trim(), 10);
        if (Number.isFinite(n) && n > 0 && n <= citations.length) {
          allRefs.push(n);
        }
      }
    }
    if (!allRefs.length) return part;

    // Dedupe by file_id so the same file doesn't badge twice in a row.
    const seen = new Set<string>();
    const unique: number[] = [];
    for (const n of allRefs) {
      const fid = citations[n - 1].file_id;
      if (!seen.has(fid)) {
        seen.add(fid);
        unique.push(n);
      }
    }

    return (
      <span key={i} className="inline-flex items-center gap-0.5 align-baseline">
        {unique.map((n) => (
          <CitationBadge
            key={n}
            n={n}
            citation={citations[n - 1]}
            onClick={() => onCiteClick?.(n - 1)}
          />
        ))}
      </span>
    );
  });
}

function CitationBadge({
  n,
  citation,
  onClick,
}: {
  n: number;
  citation: Citation;
  onClick: () => void;
}) {
  const tooltip =
    citation.page_no != null
      ? `${citation.filename} · p.${citation.page_no}`
      : citation.filename;
  return (
    <button
      type="button"
      onClick={onClick}
      title={tooltip}
      aria-label={`Source ${n}: ${tooltip}`}
      className="ml-0.5 inline-flex h-4 min-w-[1rem] items-center justify-center rounded bg-primary/15 px-1 text-[10px] font-medium leading-none text-primary transition-colors hover:bg-primary/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {n}
    </button>
  );
}

export function ThinkingBubble() {
  return (
    <div className="flex gap-3">
      <div className="flex size-8 flex-shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium">
        T
      </div>
      <div className="inline-flex items-center gap-1 rounded-lg bg-muted px-3.5 py-2.5">
        <span className="size-1.5 animate-bounce rounded-full bg-foreground/50 [animation-delay:-0.3s]" />
        <span className="size-1.5 animate-bounce rounded-full bg-foreground/50 [animation-delay:-0.15s]" />
        <span className="size-1.5 animate-bounce rounded-full bg-foreground/50" />
      </div>
    </div>
  );
}

/**
 * In-progress assistant turn rendered while tokens stream in. Renders
 * the accumulated text through markdown so headings, bullets, and
 * **bold** look right as soon as they arrive — instead of showing the
 * raw `*` / `#` characters and only formatting after the stream ends.
 *
 * Citations may arrive partway through the stream (after each `search`
 * tool call). When present, `[N]` markers in the text resolve to live
 * clickable badges immediately. Markers without a corresponding
 * citation stay as plain text until their entry appears.
 *
 * `toolEvents` (when present) renders the agent's in-flight tool-call
 * strip above the text — what the user sees while the agent
 * researches before producing the final answer.
 */
export function StreamingBubble({
  chunks,
  toolEvents,
  citations,
  onCiteClick,
}: {
  chunks: string[];
  toolEvents?: ToolStripItem[];
  citations?: Citation[];
  onCiteClick?: (index: number) => void;
}) {
  const hasTools = (toolEvents?.length ?? 0) > 0;
  const text = chunks.join("");
  const hasText = text.length > 0;
  if (!hasText && !hasTools) return <ThinkingBubble />;
  return (
    <div className="flex gap-3">
      <div className="flex size-8 flex-shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium">
        T
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-col gap-2">
          {hasTools && <ToolCallStrip items={toolEvents!} />}
          {hasText && (
            <AssistantMarkdown
              content={text}
              citations={citations ?? []}
              onCiteClick={onCiteClick}
            />
          )}
        </div>
      </div>
    </div>
  );
}
