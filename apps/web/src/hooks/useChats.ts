import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import {
  api,
  type ApiError,
  type Chat,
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
      const key = chatKey(projectId, chatId);
      const cached = qc.getQueryData<ChatWithMessages>(key);
      if (cached) {
        qc.setQueryData<ChatWithMessages>(key, {
          ...cached,
          messages: [...cached.messages, pair.user, pair.assistant],
        });
      } else {
        qc.invalidateQueries({ queryKey: key });
      }
      // Sidebar reorders by updated_at.
      qc.invalidateQueries({ queryKey: chatsKey(projectId) });
    },
  });
}
