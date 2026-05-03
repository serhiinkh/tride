import { useEffect, useRef } from "react";

import { MessageBubble, ThinkingBubble } from "@/components/chat/MessageBubble";
import { type ChatMessage } from "@/lib/api";

type Props = {
  messages: ChatMessage[];
  isThinking: boolean;
  /** Receives the message + 0-based citation index when the user clicks a
   *  citation pill or sources-row inside an assistant message. */
  onCiteClick?: (message: ChatMessage, citationIndex: number) => void;
};

export function MessageList({ messages, isThinking, onCiteClick }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);

  // Scroll-to-bottom on new messages or when the assistant starts thinking.
  // Using `messages.length` as the dep avoids re-running on prop identity
  // changes that don't actually add a turn.
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, isThinking]);

  if (!messages.length && !isThinking) {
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
    <div className="flex-1 overflow-y-auto px-6 py-4">
      <div className="mx-auto flex max-w-3xl flex-col gap-4">
        {messages.map((m) => (
          <MessageBubble
            key={m.id}
            message={m}
            onCiteClick={onCiteClick ? (i) => onCiteClick(m, i) : undefined}
          />
        ))}
        {isThinking && <ThinkingBubble />}
        <div ref={bottomRef} />
      </div>
    </div>
  );
}
