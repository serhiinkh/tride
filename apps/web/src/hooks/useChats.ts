import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import {
  api,
  ApiError,
  type Chat,
  type ChatMessage,
  type ChatMode,
  type ChatWithMessages,
  type Citation,
  type CreateChatInput,
  type MessagePair,
  type RenameChatInput,
  type SendMessageInput,
  type ToolResult,
} from "@/lib/api";
import { filesAllKey } from "@/hooks/useFiles";
import { suggestedUpdatesAllKey } from "@/hooks/useSuggestedUpdates";
import { changesAllKey } from "@/lib/changesKey";

const chatsKey = (projectId: string) => ["projects", projectId, "chats"] as const;
const chatKey = (projectId: string, chatId: string) =>
  ["projects", projectId, "chats", chatId] as const;

export function useChats(projectId: string | undefined) {
  return useQuery<Chat[], ApiError>({
    queryKey: chatsKey(projectId ?? ""),
    queryFn: () => api.chats.list(projectId!),
    enabled: !!projectId,
  });
}

export function useChat(projectId: string | undefined, chatId: string | undefined) {
  return useQuery<ChatWithMessages, ApiError>({
    queryKey: chatKey(projectId ?? "", chatId ?? ""),
    queryFn: () => api.chats.get(projectId!, chatId!),
    enabled: !!projectId && !!chatId,
  });
}

export function useCreateChat(
  projectId: string,
  { navigateOnSuccess = true }: { navigateOnSuccess?: boolean } = {},
) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation<Chat, ApiError, CreateChatInput | void>({
    mutationFn: (input) => api.chats.create(projectId, input ?? {}),
    onSuccess: (chat) => {
      qc.invalidateQueries({ queryKey: chatsKey(projectId) });
      qc.setQueryData<ChatWithMessages>(chatKey(projectId, chat.id), {
        chat,
        messages: [],
      });
      if (navigateOnSuccess) navigate(`/projects/${projectId}/chat/${chat.id}`);
    },
  });
}

export function useDeleteChat(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (chatId) => api.chats.delete(projectId, chatId),
    onSuccess: (_, chatId) => {
      // Remove it immediately so the chat index cannot resume a deleted chat
      // while the refreshed list is still in flight.
      qc.setQueryData<Chat[]>(chatsKey(projectId), (chats) =>
        chats?.filter((chat) => chat.id !== chatId),
      );
      qc.invalidateQueries({ queryKey: chatsKey(projectId) });
      qc.removeQueries({ queryKey: chatKey(projectId, chatId) });
    },
  });
}

export function useRenameChat(projectId: string) {
  const qc = useQueryClient();
  return useMutation<
    Chat,
    ApiError,
    { chatId: string; input: RenameChatInput }
  >({
    mutationFn: ({ chatId, input }) => api.chats.rename(projectId, chatId, input),
    onSuccess: (chat) => {
      qc.invalidateQueries({ queryKey: chatsKey(projectId) });
      // Patch the cached chat-with-messages title if loaded.
      const key = chatKey(projectId, chat.id);
      const cached = qc.getQueryData<ChatWithMessages>(key);
      if (cached) {
        qc.setQueryData<ChatWithMessages>(key, { ...cached, chat });
      }
    },
  });
}

export function useSendMessage(projectId: string, chatId: string) {
  const qc = useQueryClient();
  return useMutation<MessagePair, ApiError, SendMessageInput>({
    mutationFn: (input) => api.chats.sendMessage(projectId, chatId, input),
    onSuccess: (pair) => {
      // Optimistically append both messages so the UI doesn't flash.
      appendMessage(qc, projectId, chatId, pair.user);
      appendMessage(qc, projectId, chatId, pair.assistant);
      // Sidebar reorders by updated_at.
      qc.invalidateQueries({ queryKey: chatsKey(projectId) });
    },
  });
}

/** Create a file an answer prepared. The saved message then links to it. */
export function useCreateDraftedFile(projectId: string, chatId: string, messageId: string) {
  const qc = useQueryClient();
  return useMutation<
    ChatMessage,
    ApiError,
    { eventId: string; filename: string; folderId: string | null }
  >({
    mutationFn: ({ eventId, filename, folderId }) =>
      api.chats.createDraftedFile(projectId, chatId, messageId, eventId, {
        filename,
        folder_id: folderId,
      }),
    onSuccess: (updated) => {
      qc.setQueryData<ChatWithMessages>(chatKey(projectId, chatId), (cached) =>
        cached && {
          ...cached,
          messages: cached.messages.map((m) => (m.id === updated.id ? updated : m)),
        },
      );
      qc.invalidateQueries({ queryKey: filesAllKey(projectId) });
      qc.invalidateQueries({ queryKey: changesAllKey(projectId) });
    },
  });
}

/**
 * Streaming counterpart of `useSendMessage`. Appends the user turn to the
 * cache as soon as the server confirms it, accumulates `streamingText` as
 * tokens arrive, and replaces the streaming bubble with the persisted
 * assistant message at the end.
 *
 * `cancel()` requests a durable backend stop and keeps reading its saved
 * terminal answer. Navigation only aborts the fetch, leaving the server to
 * finish. Acceptance clears the submitted draft, and Stop never restores it.
 */
/** UI state for one tool the agent invoked. `summary` arrives later via
 *  the matching `tool_result` event — until then the strip shows a
 *  spinner with `arguments` rendered as the in-flight label.
 *  For thought items (`name === "thought"`) `summary` accumulates
 *  reasoning chunks; `thoughtComplete` flips to true once any
 *  non-thought event arrives, signalling the model has moved on. */
export type StreamingToolEvent = {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  result?: ToolResult | null;
  summary: string | null; // null while the call is in flight
  thoughtComplete?: boolean;
};

export type FailedChatRequest = {
  content: string;
  mode: ChatMode;
  requestId: string;
  targetChatId: string;
  replaceFromMessageId?: string;
};

export function useStreamMessage(projectId: string, chatId: string) {
  const qc = useQueryClient();
  const [isStreaming, setIsStreaming] = useState(false);
  const [isStopping, setIsStopping] = useState(false);
  // Each chunk is kept separate so we could re-introduce per-chunk fade
  // animations later; today we just join() them for rendering.
  const [streamingChunks, setStreamingChunks] = useState<string[]>([]);
  const [streamingTools, setStreamingTools] = useState<StreamingToolEvent[]>([]);
  // Cumulative citations as the agent harvests search hits. Used by
  // the streaming bubble so [N] markers become clickable badges as
  // soon as their evidence arrives — not only after the final
  // `assistant` event swap.
  const [streamingCitations, setStreamingCitations] = useState<Citation[]>([]);
  const [failure, setFailure] = useState<FailedChatRequest | null>(null);
  const activeRequest = useRef<FailedChatRequest | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Keep the draft-to-saved-chat transition alive. Leave other chats' work
  // on the server and prevent its events from appearing in the new chat.
  useEffect(() => {
    if (activeRequest.current && activeRequest.current.targetChatId !== chatId) {
      abortRef.current?.abort();
      abortRef.current = null;
      activeRequest.current = null;
      setIsStreaming(false);
      setIsStopping(false);
      setStreamingChunks([]);
      setStreamingTools([]);
      setStreamingCitations([]);
    }
    setFailure((previous) => previous?.targetChatId === chatId ? previous : null);
  }, [projectId, chatId]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const streamingText = streamingChunks.join("");

  const send = async (
    content: string,
    mode: ChatMode = "standard",
    /** When set, the chat is truncated from this user message id
     *  (inclusive — original turn AND its assistant reply) before
     *  `content` runs as a fresh user turn. Powers edit-and-resend. */
    replaceFromMessageId?: string,
    // A draft's first send already has its new id before the route rerenders.
    targetChatId = chatId,
    requestId: string = crypto.randomUUID(),
    onAccepted?: () => void,
  ): Promise<boolean> => {
    if (abortRef.current) return false;
    const request = { content, mode, requestId, targetChatId, replaceFromMessageId };
    activeRequest.current = request;
    setFailure(null);
    setStreamingChunks([]);
    setStreamingTools([]);
    setStreamingCitations([]);
    setIsStreaming(true);
    setIsStopping(false);

    const previous = qc.getQueryData<ChatWithMessages>(chatKey(projectId, targetChatId));
    // Optimistic truncation: drop the message we're replacing + every
    // later message from the local cache so the UI shows the new
    // history immediately. The `user` event for the new turn will land
    // back into the (now-truncated) list when the stream starts.
    if (replaceFromMessageId) {
      truncateMessagesFrom(qc, projectId, targetChatId, replaceFromMessageId);
    }

    const controller = new AbortController();
    abortRef.current = controller;
    let wasStopped = false;
    let accepted = false;
    let answer: ChatMessage | undefined;

    try {
      for await (const ev of api.chats.streamMessage(
        projectId,
        targetChatId,
        {
          content,
          mode,
          replace_from_message_id: replaceFromMessageId,
          request_id: requestId,
        },
        controller.signal,
      )) {
        if (abortRef.current !== controller) return false;
        // Any non-thought event means the model has stopped emitting
        // thought chunks — flip every in-flight thought to complete so
        // its pill stops showing the spinner. Cheap and idempotent.
        if (ev.event !== "thought") {
          setStreamingTools((prev) =>
            prev.some(
              (t) => t.name === "thought" && t.thoughtComplete === false,
            )
              ? prev.map((t) =>
                  t.name === "thought" && t.thoughtComplete === false
                    ? { ...t, thoughtComplete: true }
                    : t,
                )
              : prev,
          );
        }

        if (ev.event === "user") {
          appendMessage(qc, projectId, targetChatId, ev.data);
          if (!accepted) {
            accepted = true;
            onAccepted?.();
          }
        } else if (ev.event === "token") {
          setStreamingChunks((prev) => [...prev, ev.data.text]);
        } else if (ev.event === "thought") {
          // Group provider summary chunks by id (one summary per answer).
          // Render above actual actions in the activity list (name === "thought").
          // `summary` accumulates the text; `thoughtComplete=false`
          // keeps the spinner spinning until a non-thought event flips
          // it true upstream.
          setStreamingTools((prev) => {
            const existing = prev.find((t) => t.id === ev.data.id);
            if (existing) {
              return prev.map((t) =>
                t.id === ev.data.id
                  ? {
                      ...t,
                      summary: (t.summary ?? "") + ev.data.text,
                      thoughtComplete: false,
                    }
                  : t,
              );
            }
            return [
              ...prev,
              {
                id: ev.data.id,
                name: "thought",
                arguments: {},
                summary: ev.data.text,
                thoughtComplete: false,
              },
            ];
          });
        } else if (ev.event === "tool_call") {
          // Append a new in-flight entry; the matching tool_result fills
          // it in by id (matching ids are guaranteed by the agent loop).
          setStreamingTools((prev) => [
            ...prev,
            {
              id: ev.data.id,
              name: ev.data.name,
              arguments: ev.data.arguments,
              summary: null,
            },
          ]);
        } else if (ev.event === "tool_result") {
          setStreamingTools((prev) =>
            prev.map((t) =>
              t.id === ev.data.id ? { ...t, summary: ev.data.summary, result: ev.data.result } : t,
            ),
          );
        } else if (ev.event === "citations") {
          // Server sends a cumulative snapshot, not a delta — replace.
          setStreamingCitations(ev.data.citations);
        } else if (ev.event === "text_clear") {
          // Defensive fallback — the agent no longer fires this event
          // (pre-search rounds buffer text instead of streaming), but
          // we still reset on it in case a future code path needs it.
          setStreamingChunks([]);
        } else if (ev.event === "assistant") {
          answer = ev.data;
          wasStopped = ev.data.status === "stopped";
          appendMessage(qc, projectId, targetChatId, ev.data);
          if (ev.data.tool_events?.some((event) => event.result?.proposal)) {
            qc.invalidateQueries({ queryKey: suggestedUpdatesAllKey(projectId) });
          }
        } else if (ev.event === "error") {
          throw new ApiError(0, null, "Couldn't complete the answer.");
        }
      }
      qc.invalidateQueries({ queryKey: chatKey(projectId, targetChatId) });
      if (answer?.citations?.length && !wasStopped) {
        // Not awaited: the next question can be sent right away. Without a result the
        // answer simply stays as it is.
        void api.chats
          .checkCitations(projectId, targetChatId, answer.id)
          .then(() => qc.invalidateQueries({ queryKey: chatKey(projectId, targetChatId) }))
          .catch(() => undefined);
      }
      return !wasStopped;
    } catch {
      if (abortRef.current !== controller || controller.signal.aborted) return false;
      // The server rolls back failed user turns and edit truncation. Remove
      // their provisional events too, while keeping the failed question locally.
      if (previous) qc.setQueryData(chatKey(projectId, targetChatId), previous);
      setFailure(request);
      return false;
    } finally {
      if (abortRef.current === controller) {
        setIsStreaming(false);
        setIsStopping(false);
        setStreamingChunks([]);
        setStreamingTools([]);
        setStreamingCitations([]);
        abortRef.current = null;
        activeRequest.current = null;
        qc.invalidateQueries({ queryKey: chatsKey(projectId) });
      }
    }
  };

  const retry = (onAccepted?: () => void) => failure
    ? send(
        failure.content,
        failure.mode,
        failure.replaceFromMessageId,
        failure.targetChatId,
        failure.requestId,
        onAccepted,
      )
    : Promise.resolve(false);

  const cancel = async () => {
    const request = activeRequest.current;
    if (!request || isStopping) return;
    setIsStopping(true);
    try {
      await api.chats.stopGeneration(projectId, request.targetChatId, request.requestId);
      // Keep reading until the backend saves the stopped answer. A disconnect
      // is independent of an intentional stop and must not hide persistence errors.
    } catch {
      if (activeRequest.current === request) {
        setIsStopping(false);
        toast.error("Couldn't stop the answer. Please try again.");
      }
    }
  };

  return {
    send,
    cancel,
    isStreaming,
    isStopping,
    streamingText,
    streamingChunks,
    streamingTools,
    streamingCitations,
    failure: failure?.targetChatId === chatId ? failure : null,
    retry,
  };
}

function appendMessage(
  qc: QueryClient,
  projectId: string,
  chatId: string,
  message: ChatMessage,
) {
  const key = chatKey(projectId, chatId);
  const cached = qc.getQueryData<ChatWithMessages>(key);
  if (cached) {
    // Guard against duplicates if the user event arrives + the regular query
    // re-fetches around the same time.
    if (cached.messages.some((m) => m.id === message.id)) return;
    qc.setQueryData<ChatWithMessages>(key, {
      ...cached,
      messages: [...cached.messages, message],
    });
  } else {
    qc.invalidateQueries({ queryKey: key });
  }
}

/** Optimistic counterpart to the server's `replace_from_message_id`
 *  truncation. Drops the message + every later one from the cache so
 *  the edit-and-resend UX feels immediate; the new user turn lands on
 *  the truncated tail when the stream's `user` event arrives. */
function truncateMessagesFrom(
  qc: QueryClient,
  projectId: string,
  chatId: string,
  fromMessageId: string,
) {
  const key = chatKey(projectId, chatId);
  const cached = qc.getQueryData<ChatWithMessages>(key);
  if (!cached) return;
  const idx = cached.messages.findIndex((m) => m.id === fromMessageId);
  if (idx < 0) return;
  qc.setQueryData<ChatWithMessages>(key, {
    ...cached,
    messages: cached.messages.slice(0, idx),
  });
}
