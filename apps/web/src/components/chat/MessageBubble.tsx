import { AssistantMarkdown } from "@/components/chat/AssistantMarkdown";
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
          // Persisted messages are by definition finished — never show
          // a thought pill as still in flight on a saved message.
          thoughtComplete: e.name === "thought" ? true : undefined,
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
