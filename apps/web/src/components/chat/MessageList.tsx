import { useEffect, useRef } from "react";

import { MessageBubble, StreamingBubble } from "@/components/chat/MessageBubble";
import { type StreamingToolEvent } from "@/hooks/useChats";
import { type ChatMessage } from "@/lib/api";

type Props = {
  messages: ChatMessage[];
  /** True while a streaming response is in flight. When set, `streamingText`
   *  (possibly empty during the warm-up before the first token) renders as
   *  the in-progress assistant bubble. */
  isStreaming: boolean;
  streamingText: string;
  /** Tool calls the agent has made for the in-flight message. Rendered
   *  above the streaming bubble; null/undefined for non-streaming. */
  streamingTools?: StreamingToolEvent[];
  /** Receives the message + 0-based citation index when the user clicks a
   *  citation pill or sources-row inside an assistant message. */
  onCiteClick?: (message: ChatMessage, citationIndex: number) => void;
};

export function MessageList({
  messages,
  isStreaming,
  streamingText,
  streamingTools,
  onCiteClick,
}: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);

  // Auto-scroll on new messages, when streaming starts/stops, and as tokens
  // accumulate so the user follows the tail. Token-rate scrolls are cheap
  // since `behavior: 'auto'` skips the smooth animation.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({
      behavior: isStreaming ? "auto" : "smooth",
      block: "end",
    });
  }, [messages.length, isStreaming, streamingText]);

  if (!messages.length && !isStreaming) {
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <p className="text-sm text-muted-foreground">
          Ask a question to get started. Answers are grounded in this project's
          files.
        </p>
      </div>
    );
  }

  return (
    <div className="scrollbar-thin flex-1 overflow-y-auto px-6 py-4">
      <div className="mx-auto flex max-w-3xl flex-col gap-4">
        {messages.map((m) => (
          <MessageBubble
            key={m.id}
            message={m}
            onCiteClick={onCiteClick ? (i) => onCiteClick(m, i) : undefined}
          />
        ))}
        {isStreaming && (
          <StreamingBubble text={streamingText} toolEvents={streamingTools} />
        )}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
