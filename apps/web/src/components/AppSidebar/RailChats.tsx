import { Check, MessagesSquare } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { RailTooltip } from "@/components/AppSidebar/RailTooltip";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useChats } from "@/hooks/useChats";
import { cn } from "@/lib/utils";

/** Chat history for the collapsed sidebar. Rename and delete stay in the full list. */
export function RailChats({ projectId }: { projectId: string }) {
  const { chatId } = useParams<{ chatId: string }>();
  const chats = useChats(projectId);

  return (
    <DropdownMenu>
      <RailTooltip label="Chats">
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className={cn("size-8 shrink-0", chatId ? "bg-accent text-accent-foreground" : "text-muted-foreground")}
            aria-label="Chats"
          >
            <MessagesSquare aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
      </RailTooltip>
      <DropdownMenuContent side="right" sideOffset={12} align="start" className="scrollbar-thin max-h-[min(28rem,80vh)] w-72 overflow-y-auto">
        <div className="px-2 py-1.5 text-xs text-muted-foreground">Chats</div>
        {chats.isLoading ? <DropdownMenuItem disabled>Loading chats…</DropdownMenuItem>
          : chats.isError ? (
            <DropdownMenuItem onSelect={(event) => {
              event.preventDefault();
              void chats.refetch();
            }}>Couldn't load chats. Try again</DropdownMenuItem>
          )
          : chats.data?.length ? chats.data.map((chat) => (
            <DropdownMenuItem key={chat.id} asChild>
              <Link
                to={`/projects/${projectId}/chat/${chat.id}`}
                title={chat.title}
                aria-current={chat.id === chatId ? "page" : undefined}
              >
                <span className="min-w-0 flex-1 truncate">{chat.title}</span>
                {chat.id === chatId && <Check aria-hidden="true" className="size-3.5 shrink-0" />}
              </Link>
            </DropdownMenuItem>
          )) : <DropdownMenuItem disabled>Your chats will appear here.</DropdownMenuItem>}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
