import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  api,
  ApiError,
  type Chat,
  type ChatMessage,
  type ChatWithMessages,
  type CreateChatInput,
  type MessagePair,
  type RenameChatInput,
  type SendMessageInput,
} from "@/lib/api";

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

export function useCreateChat(projectId: string) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation<Chat, ApiError, CreateChatInput | void>({
    mutationFn: (input) => api.chats.create(projectId, input ?? {}),
    onSuccess: (chat) => {
      qc.invalidateQueries({ queryKey: chatsKey(projectId) });
      navigate(`/projects/${projectId}/chat/${chat.id}`);
    },
  });
}

export function useDeleteChat(projectId: string) {
  const qc = useQueryClient();
  return useMutation<void, ApiError, string>({
    mutationFn: (chatId) => api.chats.delete(projectId, chatId),
    onSuccess: (_, chatId) => {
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

/**
 * Streaming counterpart of `useSendMessage`. Appends the user turn to the
 * cache as soon as the server confirms it, accumulates `streamingText` as
 * tokens arrive, and replaces the streaming bubble with the persisted
 * assistant message at the end.
 *
 * `cancel()` aborts the fetch — the server keeps generating + persisting,
 * so the answer lands in the DB regardless. The next visit to the chat will
 * surface it via the regular `useChat` query.
 */
/** UI state for one tool the agent invoked. `summary` arrives later via
 *  the matching `tool_result` event — until then the strip shows a
 *  spinner with `arguments` rendered as the in-flight label. */
export type StreamingToolEvent = {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  summary: string | null; // null while the call is in flight
};

export function useStreamMessage(projectId: string, chatId: string) {
  const qc = useQueryClient();
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [streamingTools, setStreamingTools] = useState<StreamingToolEvent[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const send = async (content: string) => {
    if (isStreaming) return;
    setError(null);
    setStreamingText("");
    setStreamingTools([]);
    setIsStreaming(true);
    const controller = new AbortController();
    abortRef.current = controller;

    let acc = "";
    try {
      for await (const ev of api.chats.streamMessage(
        projectId,
        chatId,
        { content },
        controller.signal,
      )) {
        if (ev.event === "user") {
          appendMessage(qc, projectId, chatId, ev.data);
        } else if (ev.event === "token") {
          acc += ev.data.text;
          setStreamingText(acc);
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
              t.id === ev.data.id ? { ...t, summary: ev.data.summary } : t,
            ),
          );
        } else if (ev.event === "assistant") {
          appendMessage(qc, projectId, chatId, ev.data);
        } else if (ev.event === "error") {
          setError(new ApiError(0, null, ev.data.message));
        }
      }
    } catch (e) {
      // AbortError from the user navigating away or hitting cancel is fine —
      // the server keeps writing in the background. Anything else surfaces.
      const name = e instanceof Error ? e.name : "";
      if (name !== "AbortError") {
        setError(
          e instanceof ApiError ? e : new ApiError(0, null, String(e)),
        );
      }
    } finally {
      setIsStreaming(false);
      setStreamingText("");
      setStreamingTools([]);
      abortRef.current = null;
      // updated_at moved on the server → resort the sidebar.
      qc.invalidateQueries({ queryKey: chatsKey(projectId) });
    }
  };

  const cancel = () => abortRef.current?.abort();

  return { send, cancel, isStreaming, streamingText, streamingTools, error };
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
