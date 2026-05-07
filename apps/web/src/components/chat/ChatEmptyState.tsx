import { Plus } from "lucide-react";
import { Navigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useChats, useCreateChat } from "@/hooks/useChats";

/**
 * Index route for `/projects/:id/chat`. Redirects to the most recently
 * updated chat when any exist; otherwise renders a single "start chat"
 * button. Deliberately no useEffect-driven auto-create — StrictMode would
 * double-fire it and produce ghost chats.
 */
export function ChatEmptyState() {
  const { projectId } = useParams<{ projectId: string }>();
  const chats = useChats(projectId);
  const createChat = useCreateChat(projectId!);

  if (!projectId || chats.isLoading) {
    return <div className="flex flex-1" />;
  }

  if (chats.isError) {
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <p className="text-sm text-destructive">
          Failed to load chats: {chats.error.message}
        </p>
      </div>
    );
  }

  // Land on the most recent chat. The list is already ordered updated_at DESC.
  if (chats.data && chats.data.length > 0) {
    return (
      <Navigate
        to={`/projects/${projectId}/chat/${chats.data[0].id}`}
        replace
      />
    );
  }

  // No chats yet — single button entry-point. useCreateChat navigates to the
  // new chat on success.
  const onStart = () =>
    createChat.mutate(undefined, {
      onError: (err) =>
        toast.error("Couldn't start chat", { description: err.message }),
    });

  return (
    <div className="flex flex-1 items-center justify-center p-6">
      <Button onClick={onStart} disabled={createChat.isPending} size="lg">
        <Plus className="mr-1.5 size-4" />
        {createChat.isPending ? "Creating…" : "Start your first chat"}
      </Button>
    </div>
  );
}
