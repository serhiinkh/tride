import { FileText } from "lucide-react";
import { Fragment } from "react";

import { type ChatMessage, type Citation } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  message: ChatMessage;
  /** Called when the user clicks an inline citation pill.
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
          <div
            className={cn(
              "whitespace-pre-wrap break-words rounded-lg px-3.5 py-2 text-sm",
              isUser
                ? "bg-primary text-primary-foreground"
                : "bg-muted text-foreground",
            )}
          >
            {isUser ? (
              message.content
            ) : (
              <ContentWithCitations
                content={message.content}
                citations={citations}
                onCiteClick={onCiteClick}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

/**
 * Splits an assistant message on bracketed citation refs like [1], [2,3] and
 * renders each ref as a clickable filename pill with page number. The model
 * prompts for [N]-style refs but is permissive on whitespace + commas, so we
 * accept `[1, 2]` as well.
 *
 * Indices in the prose are 1-based; we hand 0-based indices back to the
 * onCiteClick caller so they match the `citations` array.
 */
function ContentWithCitations({
  content,
  citations,
  onCiteClick,
}: {
  content: string;
  citations: Citation[];
  onCiteClick?: (index: number) => void;
}) {
  if (!citations.length) return <>{content}</>;

  const parts = content.split(/(\[[\d,\s]+\])/g);
  return (
    <>
      {parts.map((part, i) => {
        const match = /^\[([\d,\s]+)\]$/.exec(part);
        if (!match) return <Fragment key={i}>{part}</Fragment>;
        const refs = match[1]
          .split(",")
          .map((s) => parseInt(s.trim(), 10))
          .filter((n) => Number.isFinite(n) && n > 0 && n <= citations.length);
        if (!refs.length) return <Fragment key={i}>{part}</Fragment>;
        return (
          <Fragment key={i}>
            {refs.map((ref, j) => (
              <Fragment key={j}>
                {j > 0 && " "}
                <CitationPill
                  citation={citations[ref - 1]}
                  onClick={() => onCiteClick?.(ref - 1)}
                />
              </Fragment>
            ))}
          </Fragment>
        );
      })}
    </>
  );
}

function CitationPill({
  citation,
  onClick,
}: {
  citation: Citation;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={citation.filename}
      className="mx-0.5 inline-flex max-w-[220px] items-baseline gap-1 rounded bg-primary/15 px-1.5 py-0.5 align-baseline text-[11px] font-medium text-primary transition-colors hover:bg-primary/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <FileText className="size-3 flex-shrink-0 self-center" />
      <span className="truncate">{citation.filename}</span>
      {citation.page_no != null && (
        <span className="flex-shrink-0 text-primary/60">· p.{citation.page_no}</span>
      )}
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
 * blinking caret. Citations don't render until the full message lands —
 * the [N] refs in `text` show literally during streaming.
 */
export function StreamingBubble({ text }: { text: string }) {
  if (!text) return <ThinkingBubble />;
  return (
    <div className="flex gap-3">
      <div className="flex size-8 flex-shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium">
        T
      </div>
      <div className="min-w-0 flex-1">
        <div className="inline-block max-w-full whitespace-pre-wrap break-words rounded-lg bg-muted px-3.5 py-2 text-sm text-foreground">
          {text}
          <span className="ml-0.5 inline-block h-3.5 w-[2px] translate-y-0.5 animate-pulse bg-foreground/70 align-middle" />
        </div>
      </div>
    </div>
  );
}
