import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { useCreateChat } from "@/hooks/useChats";

/** Router state that makes a new chat send its first message by itself. */
export type AskState = { ask?: string } | null;

export function useAskInNewChat(projectId: string) {
  const navigate = useNavigate();
  const create = useCreateChat(projectId, { navigateOnSuccess: false });
  const ask = (question: string) =>
    create.mutate(undefined, {
      onSuccess: (chat) => {
        const state: AskState = { ask: question };
        void navigate(`/projects/${projectId}/chat/${chat.id}`, { state });
      },
      onError: (error) => toast.error("Could not start a chat", { description: error.message }),
    });
  return { ask, isPending: create.isPending };
}
