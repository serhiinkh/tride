import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { Children, cloneElement, createContext, isValidElement, type ReactNode, useContext, useMemo } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { MarkdownPre } from "@/components/chat/MarkdownPre";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { type Citation, type CitationCheck } from "@/lib/api";
import { checkFor, isCitationCode, numberedClusters, plainExcerpt, splitCitationText, uniqueCitationRefs } from "@/lib/citations";
import { cn } from "@/lib/utils";

type Props = {
  content: string;
  variant?: "answer" | "activity" | "summary";
  /** Citations referenced via inline `[N]` markers in the content. Pass
   *  an empty array to disable badge promotion (used while streaming
   *  before the citation snapshot lands, and for non-citation prose
   *  like the agent's thought text). */
  citations: Citation[];
  /** Receives the 0-based citation index when the user clicks a badge, and the number
   *  of its marker group once the answer was checked. */
  onCiteClick?: (index: number, marker?: number) => void;
};

type Cited = Pick<Props, "citations" | "onCiteClick">;

const CitationContext = createContext<Cited>({ citations: [] });

/** Text with its `[N]` markers turned into badges. Works on the React tree, not the
 *  Markdown source, so badges survive inside lists, bold and so on. */
function WithBadges({ children }: { children?: ReactNode }) {
  return withBadges(children, useContext(CitationContext));
}

function withBadges(children: ReactNode, cited: Cited): ReactNode {
  if (cited.citations.length === 0) return children;
  return Children.map(children, (child) => {
    if (typeof child === "string") {
      return splitCitations(child, cited.citations, cited.onCiteClick);
    }
    if (isValidElement<{ children?: ReactNode }>(child)) {
      // Nested blocks such as a list in a list add their own badges.
      if (typeof child.type === "function") return child;
      if (child.type === "code") {
        // `items[1]` is code. A lone `[1]` is a citation in the wrong format.
        const code = child.props.children;
        return typeof code === "string" && isCitationCode(code, cited.citations.length)
          ? splitCitations(code.trim(), cited.citations, cited.onCiteClick)
          : child;
      }
      if (child.props.children !== undefined) {
        return cloneElement(child, undefined, withBadges(child.props.children, cited));
      }
    }
    return child;
  });
}

/** Defined once. Components created during render would be new ones on every
 *  streamed word, and React would rebuild everything inside them.
 *
 *  `node` is react-markdown's own and must not reach the DOM. */
const COMPONENTS: Components = {
  pre: MarkdownPre,
  p: ({ children, node: _node, ...props }) => <p {...props}><WithBadges>{children}</WithBadges></p>,
  li: ({ children, node: _node, ...props }) => <li {...props}><WithBadges>{children}</WithBadges></li>,
  h1: ({ children, node: _node, ...props }) => <h1 {...props}><WithBadges>{children}</WithBadges></h1>,
  h2: ({ children, node: _node, ...props }) => <h2 {...props}><WithBadges>{children}</WithBadges></h2>,
  h3: ({ children, node: _node, ...props }) => <h3 {...props}><WithBadges>{children}</WithBadges></h3>,
  h4: ({ children, node: _node, ...props }) => <h4 {...props}><WithBadges>{children}</WithBadges></h4>,
  th: ({ children, node: _node, ...props }) => <th {...props}><WithBadges>{children}</WithBadges></th>,
  td: ({ children, node: _node, ...props }) => <td {...props}><WithBadges>{children}</WithBadges></td>,
  // Never load images from model output. Answers are shaped by document text, so a
  // prompt-injected document could otherwise smuggle data out in an image URL that
  // loads on render.
  img: ({ alt }) => (alt ? <span>[image: {alt}]</span> : null),
  // Links only open on click. Keep them out of this tab and strip the referrer so
  // the destination never learns the chat URL.
  a: ({ children, node: _node, ...props }) => (
    <a {...props} target="_blank" rel="noopener noreferrer nofollow" referrerPolicy="no-referrer">
      {children}
    </a>
  ),
};

/**
 * Markdown body used for assistant messages, the streaming bubble, file
 * summaries, and the agent's thought pills. Renders standard markdown via remark-gfm
 * and replaces inline `[N]` citation markers with small numbered
 * badges. Within any one bracket-cluster (e.g. `[1] [2] [3]`) we dedupe
 * by `chunk_id` so every distinct passage keeps its clickable number.
 *
 * Lives in its own module so both MessageBubble and ToolCallStrip can
 * use it without forming a circular import (ToolCallStrip ↔
 * MessageBubble would otherwise cycle).
 */
export function AssistantMarkdown({ content, citations, onCiteClick, variant = "answer" }: Props) {
  const cited = useMemo(() => ({ citations, onCiteClick }), [citations, onCiteClick]);
  const text = useMemo(
    () => (citations.some((citation) => citation.checks) ? numberedClusters(content) : content),
    [citations, content],
  );

  return (
    <div className={cn(
      "prose max-w-none prose-li:my-0.5 prose-pre:my-2 prose-pre:bg-muted prose-pre:text-foreground prose-code:before:hidden prose-code:after:hidden [&>:first-child]:mt-0 last:[&>:last-child]:mb-0",
      variant === "activity"
        ? "prose-sm text-[13px] leading-5 text-muted-foreground prose-p:my-1.5 prose-ul:my-1.5 prose-ol:my-1.5 prose-headings:mb-1 prose-headings:mt-3 prose-headings:text-[13px] prose-headings:font-medium prose-headings:leading-5 prose-headings:text-muted-foreground prose-strong:font-medium prose-strong:text-muted-foreground prose-em:text-muted-foreground prose-code:text-muted-foreground prose-blockquote:text-muted-foreground"
        : variant === "summary"
          ? "prose-sm break-words text-sm leading-relaxed text-foreground prose-p:my-2 prose-ul:my-2 prose-ul:pl-4 prose-li:my-1 prose-li:pl-0 prose-strong:font-medium prose-strong:text-foreground prose-a:text-foreground prose-headings:my-2 prose-headings:text-sm prose-headings:text-foreground"
        : "prose-base px-1 py-1 text-foreground prose-p:my-2 prose-ul:my-2 prose-ol:my-2 prose-headings:my-2 prose-a:text-foreground prose-strong:text-foreground prose-headings:text-foreground prose-em:text-foreground prose-code:text-foreground prose-blockquote:text-foreground",
    )}>
      <CitationContext.Provider value={cited}>
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTS}>
          {text}
        </ReactMarkdown>
      </CitationContext.Provider>
    </div>
  );
}

function splitCitations(
  text: string,
  citations: Citation[],
  onCiteClick?: (index: number, marker?: number) => void,
): ReactNode[] {
  return splitCitationText(text).map((part, i) => {
    if (typeof part === "string") return part;
    const unique = uniqueCitationRefs(part.refs, citations);
    if (!unique.length) return part.text;
    return (
      // Centered on the line's text, not sitting on its baseline.
      <span key={i} className="mx-0.5 inline-flex items-center gap-0.5 align-middle">
        {unique.map((n) => (
          <CitationBadge
            key={n}
            n={n}
            citation={citations[n - 1]}
            check={checkFor(citations[n - 1], part.marker)}
            onClick={() => onCiteClick?.(n - 1, part.marker)}
          />
        ))}
      </span>
    );
  });
}

function CitationBadge({
  n,
  citation,
  check,
  onClick,
}: {
  n: number;
  citation: Citation;
  check?: CitationCheck;
  onClick: () => void;
}) {
  const unconfirmed = check?.supported === false;
  const source =
    citation.page_no != null
      ? `${citation.filename} · p.${citation.page_no}`
      : citation.filename;
  const name = unconfirmed ? `${source} · Not confirmed` : source;
  // A quick look. The click opens the whole cited text, also where there is no hover.
  // The card closes when the mouse leaves the badge, or it would stay over the next one.
  return (
    <Tooltip delayDuration={300} disableHoverableContent>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={onClick}
          aria-label={`Source ${n}: ${name}`}
          className={cn(
            "inline-flex h-4 min-w-[1rem] items-center justify-center rounded px-1 text-[10px] font-medium leading-none transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring",
            unconfirmed
              ? "border border-dashed border-amber-600 text-amber-700 hover:bg-amber-500/20 dark:border-amber-400 dark:text-amber-300"
              : "bg-primary/15 text-primary hover:bg-primary/30",
          )}
        >
          {n}
          {unconfirmed && <span aria-hidden="true">?</span>}
        </button>
      </TooltipTrigger>
      <TooltipPrimitive.Portal>
        <TooltipContent
          collisionPadding={12}
          className="pointer-events-none w-80 max-w-[calc(100vw-1.5rem)] space-y-1.5 px-3.5 py-3 text-left leading-relaxed data-[state=closed]:animate-none"
        >
          <p className="font-medium [overflow-wrap:anywhere]">
            {citation.filename}
            {citation.page_no != null && (
              <span className="font-normal text-muted-foreground"> · Page {citation.page_no}</span>
            )}
          </p>
          {unconfirmed && <p>Not confirmed. Compare the cited text with this claim.</p>}
          <p className="line-clamp-6 whitespace-pre-line text-muted-foreground [overflow-wrap:anywhere]">
            {plainExcerpt(check?.quote ?? citation.content)}
          </p>
        </TooltipContent>
      </TooltipPrimitive.Portal>
    </Tooltip>
  );
}
