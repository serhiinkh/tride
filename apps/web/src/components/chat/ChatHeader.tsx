import { MessageSquarePlus } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useCreateChat } from "@/hooks/useChats";
import { type Chat } from "@/lib/api";

/** Conversation management lives in the sidebar; the header keeps its title. */
export function ChatHeader({ projectId, chat }: { projectId: string; chat: Chat }) {
  return (
    <header className="flex h-12 shrink-0 items-center gap-2 border-b border-border px-3">
      <NewChatButton projectId={projectId} />
      <h1 className="min-w-0 truncate text-sm font-medium" title={chat.title}>{chat.title}</h1>
    </header>
  );
}

function NewChatButton({ projectId }: { projectId: string }) {
  const createChat = useCreateChat(projectId);
  return (
    <Button
      variant="ghost"
      size="icon"
      className="size-8"
      aria-label="New chat"
      title="New chat"
      disabled={createChat.isPending}
      onClick={() =>
        createChat.mutate(undefined, {
          onError: (err) =>
            toast.error("Could not start chat", { description: err.message }),
        })
      }
    >
      <MessageSquarePlus className="size-4" />
    </Button>
  );
}
