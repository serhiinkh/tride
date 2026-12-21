import { Children, cloneElement, isValidElement, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { type Citation } from "@/lib/api";
import { uniqueCitationRefs } from "@/lib/citations";
import { cn } from "@/lib/utils";

type Props = {
  content: string;
  variant?: "answer" | "activity";
  /** Citations referenced via inline `[N]` markers in the content. Pass
   *  an empty array to disable badge promotion (used while streaming
   *  before the citation snapshot lands, and for non-citation prose
   *  like the agent's thought text). */
  citations: Citation[];
  /** Receives 0-based citation index when the user clicks a badge. */
  onCiteClick?: (index: number) => void;
};

/**
 * Markdown body used for assistant messages, the streaming bubble, and
 * the agent's thought pills. Renders standard markdown via remark-gfm
 * and replaces inline `[N]` citation markers with small numbered
 * badges. Within any one bracket-cluster (e.g. `[1] [2] [3]`) we dedupe
 * by `chunk_id` so every distinct passage keeps its clickable number.
 *
 * Lives in its own module so both MessageBubble and ToolCallStrip can
 * use it without forming a circular import (ToolCallStrip ↔
 * MessageBubble would otherwise cycle).
 */
export function AssistantMarkdown({ content, citations, onCiteClick, variant = "answer" }: Props) {
  // Recursively walk react-markdown's children, finding string nodes and
  // splicing in citation badges where `[N]` patterns appear. Doing this
  // at the React-tree level (not the markdown source level) lets badges
  // survive remark's parsing — including inside lists, bold, etc.
  const transform = (children: ReactNode): ReactNode => {
    if (citations.length === 0) return children;
    return Children.map(children, (child) => {
      if (typeof child === "string") {
        return splitCitations(child, citations, onCiteClick);
      }
      if (isValidElement<{ children?: ReactNode }>(child)) {
        const props = child.props;
        if (props.children !== undefined) {
          return cloneElement(child, undefined, transform(props.children));
        }
      }
      return child;
    });
  };

  return (
    <div className={cn(
      "prose max-w-none prose-li:my-0.5 prose-pre:my-2 prose-code:before:hidden prose-code:after:hidden first:[&>:first-child]:mt-0 last:[&>:last-child]:mb-0",
      variant === "activity"
        ? "prose-sm text-[13px] leading-5 text-muted-foreground prose-p:my-1.5 prose-ul:my-1.5 prose-ol:my-1.5 prose-headings:mb-1 prose-headings:mt-3 prose-headings:text-[13px] prose-headings:font-medium prose-headings:leading-5 prose-headings:text-muted-foreground prose-strong:font-medium prose-strong:text-muted-foreground prose-em:text-muted-foreground prose-code:text-muted-foreground prose-blockquote:text-muted-foreground"
        : "prose-base px-1 py-1 text-foreground prose-p:my-2 prose-ul:my-2 prose-ol:my-2 prose-headings:my-2 prose-strong:text-foreground prose-headings:text-foreground prose-em:text-foreground prose-code:text-foreground prose-blockquote:text-foreground",
    )}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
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
          // Never load images from model output. Answers are shaped by
          // document text, so a prompt-injected document could otherwise
          // smuggle data out in an image URL that loads on render.
          img: ({ alt }) => (alt ? <span>[image: {alt}]</span> : null),
          // Links only open on click. Keep them out of this tab and strip the
          // referrer so the destination never learns the chat URL.
          a: ({ children, node: _node, ...props }) => (
            <a {...props} target="_blank" rel="noopener noreferrer nofollow" referrerPolicy="no-referrer">
              {children}
            </a>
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

    const unique = uniqueCitationRefs(allRefs, citations);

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
      className="ml-0.5 inline-flex h-4 min-w-[1rem] items-center justify-center rounded bg-primary/15 px-1 text-[10px] font-medium leading-none text-primary transition-colors hover:bg-primary/30 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring"
    >
      {n}
    </button>
  );
}
