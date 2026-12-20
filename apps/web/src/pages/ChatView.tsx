import { useEffect, useRef, useState } from "react";
import { Navigate, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { ChatHeader } from "@/components/chat/ChatHeader";
import { ChatEmptyState } from "@/components/chat/ChatEmptyState";
import { Composer } from "@/components/chat/Composer";
import { MessageList } from "@/components/chat/MessageList";
import { SourcePanel } from "@/components/chat/SourcePanel";
import {
  useChat,
  useChats,
  useCreateChat,
  useStreamMessage,
} from "@/hooks/useChats";
import { type ChatMode, type Citation } from "@/lib/api";

type ActiveCitation = { citation: Citation; index: number };

export function ChatView() {
  const { projectId, chatId } = useParams<{ projectId: string; chatId: string }>();
  const navigate = useNavigate();
  const chats = useChats(projectId);
  const chat = useChat(projectId, chatId);
  const createChat = useCreateChat(projectId!, { navigateOnSuccess: false });
  const stream = useStreamMessage(projectId!, chatId ?? "");
  const creatingRef = useRef(false);

  const [activeCitation, setActiveCitation] = useState<ActiveCitation | null>(null);

  // Reset the citation panel whenever we navigate to a different chat — the
  // citation belongs to a specific message, and it'd be confusing to see it
  // hanging in a different conversation.
  useEffect(() => {
    setActiveCitation(null);
  }, [chatId]);

  // Surface stream errors via toast.
  useEffect(() => {
    if (stream.error) {
      toast.error("Couldn't send message", { description: stream.error.message });
    }
  }, [stream.error]);

  const onSend = async (content: string, mode: ChatMode) => {
    if (creatingRef.current || stream.isStreaming) return false;
    if (chatId) {
      void stream.send(content, mode);
      return true;
    }
    creatingRef.current = true;
    try {
      const created = await createChat.mutateAsync();
      // This component stays mounted across the optional chat-id route, so the
      // first response keeps streaming while the URL becomes a saved chat.
      void stream.send(content, mode, undefined, created.id);
      navigate(`/projects/${projectId}/chat/${created.id}`, { replace: true });
      return true;
    } catch (error) {
      toast.error("Couldn't start chat", {
        description: error instanceof Error ? error.message : "Please try again.",
      });
      return false;
    } finally {
      creatingRef.current = false;
    }
  };

  // Edit-and-resend on a prior user turn. The hook truncates the local
  // cache + the server truncates the DB before streaming the new turn.
  const onEditMessage = (messageId: string, newContent: string) => {
    void stream.send(newContent, "standard", messageId);
  };

  if ((!chatId && chats.isLoading) || (chatId && chat.isLoading)) {
    return (
      <main className="flex min-w-0 flex-1 animate-pulse flex-col gap-4 p-6">
        <div className="h-6 w-48 rounded bg-muted/30" />
        <div className="h-32 flex-1 rounded bg-muted/10" />
      </main>
    );
  }

  if (!projectId || (chatId ? chat.isError || !chat.data : chats.isError)) {
    return (
      <main className="flex min-w-0 flex-1 items-center justify-center p-6">
        <p className="text-sm text-destructive">
          {chat.error?.status === 404
            ? "Chat not found."
            : chat.error?.message ?? chats.error?.message ?? "Failed to load chat"}
        </p>
      </main>
    );
  }

  if (!chatId && chats.data && chats.data.length > 0) {
    return <Navigate to={`/projects/${projectId}/chat/${chats.data[0].id}`} replace />;
  }

  // Toggle behavior: clicking the same citation pill while the panel is open
  // closes it. A different pill swaps the panel content (panel stays open).
  const onCiteClick = (message: { citations: Citation[] | null }, i: number) => {
    const c = message.citations?.[i];
    if (!c) return;
    setActiveCitation((prev) =>
      prev && prev.citation.chunk_id === c.chunk_id
        ? null
        : { citation: c, index: i + 1 },
    );
  };

  // Same toggle, but sourced from the live streaming citations array
  // (no persisted message yet). The handler is a no-op until the agent
  // has emitted at least one `citations` event.
  const onStreamingCiteClick = (i: number) => {
    const c = stream.streamingCitations[i];
    if (!c) return;
    setActiveCitation((prev) =>
      prev && prev.citation.chunk_id === c.chunk_id
        ? null
        : { citation: c, index: i + 1 },
    );
  };

  return (
    <>
      <main className="flex min-w-0 flex-1 flex-col">
        {chat.data ? (
          <ChatHeader projectId={projectId} chat={chat.data.chat} />
        ) : (
          <header className="flex h-12 shrink-0 items-center border-b px-6 text-sm font-medium">
            New chat
          </header>
        )}
        {!stream.isStreaming && !chat.data?.messages.length ? (
          <ChatEmptyState
            projectId={projectId}
            onAsk={(question) => void onSend(question, "standard")}
            disabled={stream.isStreaming || createChat.isPending}
          />
        ) : (
          <MessageList
            messages={chat.data?.messages ?? []}
            isStreaming={stream.isStreaming}
            streamingChunks={stream.streamingChunks}
            streamingTools={stream.streamingTools}
            streamingCitations={stream.streamingCitations}
            onCiteClick={onCiteClick}
            onStreamingCiteClick={onStreamingCiteClick}
            onEditMessage={onEditMessage}
          />
        )}
        <Composer onSend={onSend} disabled={stream.isStreaming || createChat.isPending} />
      </main>

      {activeCitation && (
        <SourcePanel
          projectId={projectId!}
          citation={activeCitation.citation}
          index={activeCitation.index}
          onClose={() => setActiveCitation(null)}
        />
      )}
    </>
  );
}
