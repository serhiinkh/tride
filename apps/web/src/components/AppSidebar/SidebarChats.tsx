import { useParams } from "react-router-dom";

import { NewChatButton } from "@/components/AppSidebar/NewChatButton";
import { Button } from "@/components/ui/button";
import { useChats } from "@/hooks/useChats";
import { SidebarChatRow } from "@/components/AppSidebar/SidebarChatRow";

/** Project-scoped history; the API returns most recently updated chats first. */
export function SidebarChats() {
  const { projectId } = useParams<{ projectId: string }>();
  const chats = useChats(projectId);

  if (!projectId) return <div className="flex-1" />;

  return (
    <section aria-labelledby="sidebar-chats-title" className="flex min-h-0 flex-1 flex-col gap-2 px-2 pt-4">
      <div className="flex items-center justify-between px-2">
        <h2 id="sidebar-chats-title" className="text-xs font-medium text-muted-foreground">
          Chats
        </h2>
        <NewChatButton projectId={projectId} />
      </div>
      <nav aria-label="Project chats" className="scrollbar-thin min-h-0 flex-1 overflow-y-auto pb-3">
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
              <SidebarChatRow key={chat.id} projectId={projectId} chat={chat} />
            ))}
          </ul>
        ) : (
          <p className="px-2 py-2 text-xs leading-relaxed text-muted-foreground">Your chats will appear here.</p>
        )}
      </nav>
    </section>
  );
}
