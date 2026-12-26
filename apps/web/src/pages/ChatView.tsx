import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate, useParams } from "react-router-dom";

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
import type { AskState } from "@/hooks/useAskInNewChat";
import { type ChatMode, type Citation } from "@/lib/api";
import { checkFor } from "@/lib/citations";

type ActiveCitation = {
  citation: Citation;
  index?: number;
  truncated?: boolean;
  /** Which claim's badge was clicked. */
  marker?: number;
};

export function ChatView() {
  const { projectId, chatId } = useParams<{ projectId: string; chatId: string }>();
  const navigate = useNavigate();
  const chats = useChats(projectId);
  const chat = useChat(projectId, chatId);
  const createChat = useCreateChat(projectId!, { navigateOnSuccess: false });
  const stream = useStreamMessage(projectId!, chatId ?? "");
  const creatingRef = useRef(false);
  const [startFailure, setStartFailure] = useState<{ content: string; mode: ChatMode } | null>(null);
  const [clearAfterAcceptance, setClearAfterAcceptance] = useState(0);
  const draftContent = useRef("");
  const onDraftChange = useCallback((value: string) => { draftContent.current = value; }, []);

  const [activeCitation, setActiveCitation] = useState<ActiveCitation | null>(null);

  // Reset the citation panel whenever we navigate to a different chat — the
  // citation belongs to a specific message, and it'd be confusing to see it
  // hanging in a different conversation.
  useEffect(() => {
    setActiveCitation(null);
    setStartFailure(null);
  }, [projectId, chatId]);

  const onSend = async (content: string, mode: ChatMode, onAccepted?: () => void) => {
    if (creatingRef.current || stream.isStreaming) return false;
    if (chatId) {
      setStartFailure(null);
      if (stream.failure?.content === content && stream.failure.mode === mode) {
        return stream.retry(onAccepted);
      }
      return stream.send(content, mode, undefined, chatId, undefined, onAccepted);
    }
    creatingRef.current = true;
    try {
      const created = await createChat.mutateAsync();
      // This component stays mounted across the optional chat-id route, so the
      // first response keeps streaming while the URL becomes a saved chat.
      setStartFailure(null);
      const result = stream.send(content, mode, undefined, created.id, undefined, onAccepted);
      navigate(`/projects/${projectId}/chat/${created.id}`, { replace: true });
      return await result;
    } catch {
      setStartFailure({ content, mode });
      return false;
    } finally {
      creatingRef.current = false;
    }
  };

  // Another page opened this chat with a question. Taking it out of the history entry
  // first keeps a reload or the Back button from sending it again. The timer matters:
  // React may mount the page twice in development, and leaving a mount stops its answer.
  const location = useLocation();
  const question = (location.state as AskState)?.ask;
  const isEmpty = chat.data?.messages.length === 0;
  useEffect(() => {
    if (!question || !chatId || !isEmpty) return;
    const timer = setTimeout(() => {
      void navigate(location.pathname, { replace: true, state: null });
      void onSend(question, "standard");
    });
    return () => clearTimeout(timer);
  }, [question, chatId, isEmpty]);

  const onRetry = async () => {
    const question = startFailure?.content ?? stream.failure?.content;
    const draftBeforeRetry = draftContent.current;
    const onAccepted = () => {
      if (draftBeforeRetry.trim() === question && draftContent.current === draftBeforeRetry) {
        setClearAfterAcceptance((value) => value + 1);
      }
    };
    if (startFailure) await onSend(startFailure.content, startFailure.mode, onAccepted);
    else await stream.retry(onAccepted);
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
  const onCiteClick = (message: { citations: Citation[] | null }, i: number, marker?: number) => {
    const c = message.citations?.[i];
    if (!c) return;
    setActiveCitation((prev) =>
      prev && prev.citation.chunk_id === c.chunk_id && prev.marker === marker
        ? null
        : { citation: c, index: i + 1, marker },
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
        <ChatHeader title={chat.data?.chat.title ?? "New chat"} />
        {!stream.isStreaming && !stream.failure && !startFailure && !chat.data?.messages.length ? (
          <ChatEmptyState
            projectId={projectId}
            onAsk={(question) => void onSend(question, "standard")}
            disabled={stream.isStreaming || createChat.isPending}
          />
        ) : (
          <MessageList
            projectId={projectId}
            messages={chat.data?.messages ?? []}
            failure={stream.failure ?? (startFailure ? { ...startFailure, creating: true } : null)}
            onRetry={() => void onRetry()}
            isStreaming={stream.isStreaming}
            streamingChunks={stream.streamingChunks}
            streamingTools={stream.streamingTools}
            streamingCitations={stream.streamingCitations}
            onCiteClick={onCiteClick}
            onStreamingCiteClick={onStreamingCiteClick}
            onSourceClick={(citation, truncated) => setActiveCitation({ citation, truncated })}
            onEditMessage={onEditMessage}
          />
        )}
        <Composer
          onSend={onSend}
          disabled={stream.isStreaming || createChat.isPending}
          onStop={stream.isStreaming ? () => void stream.cancel() : undefined}
          isStopping={stream.isStopping}
          onDraftChange={onDraftChange}
          clearAfterAcceptance={clearAfterAcceptance}
          conversationKey={`${projectId}/${chatId ?? "draft"}`}
        />
      </main>

      {activeCitation && (
        <SourcePanel
          projectId={projectId!}
          citation={activeCitation.citation}
          index={activeCitation.index}
          truncated={activeCitation.truncated}
          check={checkFor(activeCitation.citation, activeCitation.marker)}
          onClose={() => setActiveCitation(null)}
        />
      )}
    </>
  );
}
