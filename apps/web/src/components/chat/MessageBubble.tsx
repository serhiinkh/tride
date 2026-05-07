import { Children, cloneElement, isValidElement, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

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
            <AssistantMarkdown
              content={message.content}
              citations={citations}
              onCiteClick={onCiteClick}
            />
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
    <div className="prose prose-sm max-w-none px-1 py-1 text-foreground prose-p:my-2 prose-ul:my-2 prose-ol:my-2 prose-li:my-0.5 prose-headings:my-2 prose-pre:my-2 prose-code:before:hidden prose-code:after:hidden first:[&>:first-child]:mt-0 last:[&>:last-child]:mb-0">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          // Wrap each block-level renderer with the citation transformer so
          // any `[N]` text nodes inside it get replaced with badges.
          p: ({ children, ...props }) => <p {...props}>{transform(children)}</p>,
          li: ({ children, ...props }) => <li {...props}>{transform(children)}</li>,
          h1: ({ children, ...props }) => <h1 {...props}>{transform(children)}</h1>,
          h2: ({ children, ...props }) => <h2 {...props}>{transform(children)}</h2>,
          h3: ({ children, ...props }) => <h3 {...props}>{transform(children)}</h3>,
          h4: ({ children, ...props }) => <h4 {...props}>{transform(children)}</h4>,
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
 * In-progress assistant turn rendered while tokens stream in. Raw text + a
 * blinking caret. Citations and markdown formatting only render after the
 * stream completes — during streaming it stays as plain text so partial
 * markdown (`**unfini`) doesn't render half-rendered junk.
 */
export function StreamingBubble({ text }: { text: string }) {
  if (!text) return <ThinkingBubble />;
  return (
    <div className="flex gap-3">
      <div className="flex size-8 flex-shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium">
        T
      </div>
      <div className="min-w-0 flex-1">
        <div className="inline-block max-w-full whitespace-pre-wrap break-words px-1 py-1 text-sm text-foreground">
          {text}
          <span className="ml-0.5 inline-block h-3.5 w-[2px] translate-y-0.5 animate-pulse bg-foreground/70 align-middle" />
        </div>
      </div>
    </div>
  );
}
