import { FileText } from "lucide-react";
import { Fragment } from "react";

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { type ChatMessage, type Citation } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  message: ChatMessage;
  /** Called when the user clicks an inline [N] ref or a sources-row entry.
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
          "flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full text-xs font-medium",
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

          {!isUser && citations.length > 0 && (
            <Accordion
              type="single"
              collapsible
              className="mt-1 ml-1 w-full"
            >
              <AccordionItem value="sources" className="border-b-0">
                <AccordionTrigger className="py-1.5">
                  Sources ({citations.length})
                </AccordionTrigger>
                <AccordionContent className="space-y-1 pt-1">
                  {citations.map((c, i) => (
                    <SourceRow
                      key={c.chunk_id}
                      index={i + 1}
                      citation={c}
                      onClick={() => onCiteClick?.(i)}
                    />
                  ))}
                </AccordionContent>
              </AccordionItem>
            </Accordion>
          )}
        </div>
      </div>
    </div>
  );
}

/**
 * Splits an assistant message on bracketed citation refs like [1], [2,3].
 * Each ref becomes a clickable button; everything else is text. Permissive on
 * commas and spaces so models that emit `[1, 2]` still work.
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
                <button
                  type="button"
                  onClick={() => onCiteClick?.(ref - 1)}
                  className="inline-flex items-center rounded bg-primary/15 px-1 py-px text-[11px] font-medium text-primary hover:bg-primary/25"
                  title={citations[ref - 1].filename}
                >
                  [{ref}]
                </button>
              </Fragment>
            ))}
          </Fragment>
        );
      })}
    </>
  );
}

function SourceRow({
  index,
  citation,
  onClick,
}: {
  index: number;
  citation: Citation;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex w-full items-start gap-2 rounded px-2 py-1.5 text-left transition-colors hover:bg-accent/50"
    >
      <span className="mt-0.5 flex-shrink-0 rounded bg-primary/15 px-1.5 py-0.5 text-[10px] font-medium text-primary">
        [{index}]
      </span>
      <FileText className="mt-0.5 h-3.5 w-3.5 flex-shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <div className="truncate text-xs font-medium">
          {citation.filename}
          {citation.page_no != null && (
            <span className="ml-1 text-muted-foreground">· p.{citation.page_no}</span>
          )}
        </div>
        <div className="line-clamp-1 text-[11px] text-muted-foreground">
          {citation.content}
        </div>
      </div>
    </button>
  );
}

export function ThinkingBubble() {
  return (
    <div className="flex gap-3">
      <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium">
        T
      </div>
      <div className="inline-flex items-center gap-1 rounded-lg bg-muted px-3.5 py-2.5">
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-foreground/50 [animation-delay:-0.3s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-foreground/50 [animation-delay:-0.15s]" />
        <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-foreground/50" />
      </div>
    </div>
  );
}

/**
 * In-progress assistant turn rendered while tokens stream in. Same shape as
 * an assistant MessageBubble minus the citations accordion (we only parse
 * `[N]` refs once the full text has landed). A blinking caret marks the live
 * tail. When `text` is empty, defers to <ThinkingBubble /> so the user gets
 * an immediate "I heard you" response while we wait for the first token.
 */
export function StreamingBubble({ text }: { text: string }) {
  if (!text) return <ThinkingBubble />;
  return (
    <div className="flex gap-3">
      <div className="flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full bg-muted text-xs font-medium">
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
