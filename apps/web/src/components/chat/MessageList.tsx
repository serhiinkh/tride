import { type UIEvent, useEffect, useMemo, useRef } from "react";

import { ChatFailure } from "@/components/chat/ChatFailure";
import { MessageBubble, StreamingBubble } from "@/components/chat/MessageBubble";
import { TicketLinks } from "@/components/TicketLinks";
import { type StreamingToolEvent } from "@/hooks/useChats";
import { type ChatMessage, type Citation } from "@/lib/api";

type Props = {
  projectId: string;
  messages: ChatMessage[];
  failure?: { content: string; requestId?: string; creating?: boolean } | null;
  onRetry?: () => void;
  /** True while a streaming response is in flight. When set, the chunks
   *  (possibly empty during the warm-up before the first token) render
   *  as the in-progress assistant bubble. */
  isStreaming: boolean;
  /** Streamed text chunks accumulating during the response. */
  streamingChunks: string[];
  /** Tool calls the agent has made for the in-flight message. Rendered
   *  above the streaming bubble; null/undefined for non-streaming. */
  streamingTools?: StreamingToolEvent[];
  /** Live citations harvested as the agent searches. Lets [N] markers
   *  in the streaming text resolve to clickable badges immediately. */
  streamingCitations?: Citation[];
  /** Receives the message + 0-based citation index when the user clicks a
   *  citation pill or sources-row inside an assistant message. */
  onCiteClick?: (message: ChatMessage, citationIndex: number, marker?: number) => void;
  /** Receives the citation index when the user clicks a badge in the
   *  in-flight streaming bubble. The "message" is synthetic since the
   *  assistant turn isn't persisted yet. */
  onStreamingCiteClick?: (citationIndex: number) => void;
  onSourceClick?: (source: Citation, truncated: boolean) => void;
  /** Edit-and-resend on a user message. Receives the edited message id
   *  + the new content; the parent truncates the chat from that
   *  message and streams the new content as a fresh user turn. */
  onEditMessage?: (messageId: string, newContent: string) => void;
};

export function MessageList({
  projectId,
  messages,
  failure,
  onRetry,
  isStreaming,
  streamingChunks,
  streamingTools,
  streamingCitations,
  onCiteClick,
  onStreamingCiteClick,
  onSourceClick,
  onEditMessage,
}: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);
  // Follow the end of the chat only while the person is there. Only scrolling up lets go,
  // because a smooth scroll down also passes through places that are not the end.
  const following = useRef(true);
  const lastTop = useRef(0);
  const wasStreaming = useRef(false);
  const chatId = messages[0]?.chat_id;
  useEffect(() => {
    following.current = true;
  }, [chatId]);

  const onScroll = (event: UIEvent<HTMLDivElement>) => {
    const { scrollTop, scrollHeight, clientHeight } = event.currentTarget;
    if (scrollHeight - scrollTop - clientHeight < 48) following.current = true;
    else if (scrollTop < lastTop.current) following.current = false;
    lastTop.current = scrollTop;
  };

  // Auto-scroll on new messages, when streaming starts/stops, and as
  // chunks arrive so the user follows the tail. Token-rate scrolls are
  // cheap since `behavior: 'auto'` skips the smooth animation.
  useEffect(() => {
    if (isStreaming && !wasStreaming.current) following.current = true;
    wasStreaming.current = isStreaming;
    if (!following.current) return;
    bottomRef.current?.scrollIntoView({
      behavior: isStreaming ? "auto" : "smooth",
      block: "end",
    });
  }, [chatId, messages.length, isStreaming, streamingChunks.length, failure]);

  // Not the answer being written, whose last key may be incomplete.
  const answers = useMemo(
    () => messages.filter((message) => message.role === "assistant").map((message) => message.content),
    [messages],
  );

  if (!messages.length && !isStreaming && !failure) {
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
    <div onScroll={onScroll} className="scrollbar-thin flex-1 overflow-y-auto px-6 py-4">
      <div className="mx-auto flex max-w-prose flex-col gap-4">
        <TicketLinks projectId={projectId} texts={answers}>
          {messages.map((m) => (
            <MessageBubble
              key={m.id}
              projectId={projectId}
              message={m}
              onCiteClick={onCiteClick ? (i, marker) => onCiteClick(m, i, marker) : undefined}
              onSourceClick={onSourceClick}
              // Only user-role messages get the edit affordance; the
              // MessageBubble itself short-circuits if the message is
              // assistant-role even when onEdit is provided.
              onEdit={
                onEditMessage && !isStreaming && m.role === "user"
                  ? onEditMessage
                  : undefined
              }
            />
          ))}
          {failure && !isStreaming && (
            <>
              {!messages.some((message) => message.id === failure.requestId) && (
                <div className="self-end max-w-full whitespace-pre-wrap break-words rounded-lg bg-muted px-3.5 py-2 text-base">
                  {failure.content}
                </div>
              )}
              <ChatFailure creating={failure.creating} onRetry={() => onRetry?.()} />
            </>
          )}
          {isStreaming && (
            <StreamingBubble
              chunks={streamingChunks}
              toolEvents={streamingTools}
              citations={streamingCitations}
              onCiteClick={onStreamingCiteClick}
              onSourceClick={onSourceClick}
            />
          )}
        </TicketLinks>
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
