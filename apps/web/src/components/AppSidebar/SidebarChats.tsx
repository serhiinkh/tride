import { MessageSquarePlus } from "lucide-react";
import { NavLink, useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useChats, useCreateChat } from "@/hooks/useChats";
import { cn } from "@/lib/utils";

/** Project-scoped history; the API returns most recently updated chats first. */
export function SidebarChats() {
  const { projectId } = useParams<{ projectId: string }>();
  const chats = useChats(projectId);
  const createChat = useCreateChat(projectId!);

  if (!projectId) return <div className="flex-1" />;

  return (
    <section aria-labelledby="sidebar-chats-title" className="flex min-h-0 flex-1 flex-col gap-2 px-2 pt-4">
      <div className="flex items-center justify-between px-2">
        <h2 id="sidebar-chats-title" className="text-xs font-medium text-muted-foreground">
          Chats
        </h2>
        <Button
          variant="ghost"
          size="icon"
          className="size-7"
          aria-label="New project chat"
          title="New chat"
          disabled={createChat.isPending}
          onClick={() => createChat.mutate(undefined, {
            onError: (error) => toast.error("Couldn't start chat", { description: error.message }),
          })}
        >
          <MessageSquarePlus aria-hidden="true" />
        </Button>
      </div>
      <nav aria-label="Project chats" className="min-h-0 flex-1 overflow-y-auto pb-3">
        {chats.isLoading ? (
          <p role="status" className="px-2 py-2 text-xs text-muted-foreground">Loading chats…</p>
        ) : chats.isError ? (
          <div className="flex flex-col items-start gap-1 px-2 py-2">
            <p role="alert" className="text-xs text-muted-foreground">Couldn't load chats.</p>
            <Button variant="ghost" size="sm" onClick={() => void chats.refetch()}>Try again</Button>
          </div>
        ) : chats.data?.length ? (
          <ul className="flex flex-col gap-0.5">
            {chats.data.map((chat) => (
              <li key={chat.id}>
                <NavLink
                  to={`/projects/${projectId}/chat/${chat.id}`}
                  end
                  title={chat.title}
                  className={({ isActive }) => cn(
                    "block truncate rounded px-2 py-2 text-sm transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
                    isActive ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-accent/50 hover:text-foreground",
                  )}
                >
                  {chat.title}
                </NavLink>
              </li>
            ))}
          </ul>
        ) : (
          <p className="px-2 py-2 text-xs leading-relaxed text-muted-foreground">Your chats will appear here.</p>
        )}
      </nav>
    </section>
  );
}
