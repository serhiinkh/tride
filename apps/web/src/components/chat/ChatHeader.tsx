import {
  Check,
  ChevronDown,
  MessageSquarePlus,
  MoreVertical,
  Pencil,
  Trash2,
} from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  useChats,
  useCreateChat,
  useDeleteChat,
  useRenameChat,
} from "@/hooks/useChats";
import { type Chat } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  projectId: string;
  chat: Chat;
};

/**
 * Slim header above the chat messages. A 3-dots actions menu (Rename /
 * Delete) sits to the left of the chat title; the title itself is a
 * dropdown trigger that opens the chat-switcher list. The two are split so
 * the title only carries one purpose (switching chats), and the title's
 * hover background only covers the title text.
 */
export function ChatHeader({ projectId, chat }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(chat.title);

  return (
    <header className="flex h-12 items-center gap-1 border-b border-border px-3">
      {editing ? (
        <RenameInput
          projectId={projectId}
          chat={chat}
          draft={draft}
          setDraft={setDraft}
          onDone={() => setEditing(false)}
        />
      ) : (
        <>
          <ChatActionsMenu
            projectId={projectId}
            chat={chat}
            onRename={() => {
              setDraft(chat.title);
              setEditing(true);
            }}
          />
          <ChatTitleDropdown projectId={projectId} chat={chat} />
        </>
      )}
    </header>
  );
}

function ChatActionsMenu({
  projectId,
  chat,
  onRename,
}: {
  projectId: string;
  chat: Chat;
  onRename: () => void;
}) {
  const navigate = useNavigate();
  const deleteChat = useDeleteChat(projectId);

  const onDelete = () => {
    // Navigate FIRST so ChatView unmounts cleanly. Otherwise the cache
    // invalidation triggers `useChat` to refetch the now-deleted chat and
    // briefly renders a "Chat not found" error before the navigate lands.
    // ChatEmptyState picks the next-most-recent on landing.
    navigate(`/projects/${projectId}/chat`, { replace: true });
    deleteChat.mutate(chat.id, {
      onSuccess: () => toast.success("Chat deleted"),
      onError: (err) =>
        toast.error("Delete failed", { description: err.message }),
    });
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Chat actions"
          title="Chat actions"
        >
          <MoreVertical className="size-4" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-44">
        <DropdownMenuItem onSelect={onRename} className="gap-2">
          <Pencil className="size-3.5" /> Rename
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={onDelete}
          disabled={deleteChat.isPending}
          className="gap-2 text-destructive focus:text-destructive"
        >
          <Trash2 className="size-3.5" /> Delete
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function ChatTitleDropdown({ projectId, chat }: { projectId: string; chat: Chat }) {
  const navigate = useNavigate();
  const chats = useChats(projectId);
  const createChat = useCreateChat(projectId);

  const onNewChat = () =>
    createChat.mutate(undefined, {
      onError: (err) =>
        toast.error("Could not start chat", { description: err.message }),
    });

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        {/* `inline-flex` + `max-w-md` so the hover background hugs the title
            text instead of stretching across the whole header row. */}
        <button
          type="button"
          className="inline-flex max-w-md items-center gap-1.5 rounded px-2 py-1 text-left text-base font-medium hover:bg-accent/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <span className="truncate">{chat.title}</span>
          <ChevronDown className="size-4 flex-shrink-0 text-muted-foreground" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        <div className="max-h-72 overflow-y-auto">
          {chats.data?.map((c) => (
            <DropdownMenuItem
              key={c.id}
              onSelect={() => navigate(`/projects/${projectId}/chat/${c.id}`)}
              className="gap-2"
            >
              <Check
                className={cn(
                  "size-3.5 flex-shrink-0",
                  c.id === chat.id ? "opacity-100" : "opacity-0",
                )}
              />
              <span className="truncate">{c.title}</span>
            </DropdownMenuItem>
          ))}
        </div>
        <DropdownMenuSeparator />
        <DropdownMenuItem
          onSelect={onNewChat}
          disabled={createChat.isPending}
          className="gap-2"
        >
          <MessageSquarePlus className="size-3.5" />
          New chat
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function RenameInput({
  projectId,
  chat,
  draft,
  setDraft,
  onDone,
}: {
  projectId: string;
  chat: Chat;
  draft: string;
  setDraft: (v: string) => void;
  onDone: () => void;
}) {
  const rename = useRenameChat(projectId);

  const commit = () => {
    const next = draft.trim();
    onDone();
    if (!next || next === chat.title) {
      setDraft(chat.title);
      return;
    }
    rename.mutate(
      { chatId: chat.id, input: { title: next } },
      {
        onError: (err) => {
          setDraft(chat.title);
          toast.error("Rename failed", { description: err.message });
        },
      },
    );
  };

  return (
    <input
      autoFocus
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit();
        if (e.key === "Escape") {
          setDraft(chat.title);
          onDone();
        }
      }}
      className="ml-2 w-full max-w-md rounded bg-background px-2 py-1 text-base font-medium outline-none ring-1 ring-ring"
    />
  );
}
