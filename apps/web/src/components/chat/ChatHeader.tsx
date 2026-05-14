import {
  Check,
  ChevronDown,
  MessageSquarePlus,
  Pencil,
  Trash2,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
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
 * Slim header above the chat messages: a "new chat" icon + the chat-title
 * dropdown. The dropdown doubles as the chat-management surface — each
 * row shows a checkmark, the title, and rename / delete icons that
 * appear on hover.
 */
export function ChatHeader({ projectId, chat }: Props) {
  return (
    <header className="flex h-12 items-center gap-1 border-b border-border px-3">
      <NewChatButton projectId={projectId} />
      <ChatTitleDropdown projectId={projectId} chat={chat} />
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

function ChatTitleDropdown({ projectId, chat }: { projectId: string; chat: Chat }) {
  const chats = useChats(projectId);
  // Track which row (if any) is currently in inline-rename mode. One at a
  // time — clicking pencil on another row cancels the previous edit.
  const [renamingId, setRenamingId] = useState<string | null>(null);

  return (
    <DropdownMenu
      onOpenChange={(open) => {
        // Always exit rename mode when the dropdown closes so the next
        // open starts clean (no stale draft).
        if (!open) setRenamingId(null);
      }}
    >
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
      <DropdownMenuContent align="start" className="w-80 p-1">
        <div className="max-h-72 overflow-y-auto">
          {chats.data?.map((c) => (
            <ChatRow
              key={c.id}
              projectId={projectId}
              chat={c}
              isCurrent={c.id === chat.id}
              isRenaming={renamingId === c.id}
              onStartRename={() => setRenamingId(c.id)}
              onEndRename={() => setRenamingId(null)}
            />
          ))}
        </div>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function ChatRow({
  projectId,
  chat,
  isCurrent,
  isRenaming,
  onStartRename,
  onEndRename,
}: {
  projectId: string;
  chat: Chat;
  isCurrent: boolean;
  isRenaming: boolean;
  onStartRename: () => void;
  onEndRename: () => void;
}) {
  const navigate = useNavigate();
  const deleteChat = useDeleteChat(projectId);

  const onDelete = () => {
    // Navigate FIRST when deleting the current chat so ChatView unmounts
    // cleanly. Otherwise the cache invalidation triggers `useChat` to
    // refetch the now-deleted chat and briefly renders a "Chat not
    // found" error before the navigate lands. ChatEmptyState picks the
    // next-most-recent on landing.
    if (isCurrent) {
      navigate(`/projects/${projectId}/chat`, { replace: true });
    }
    deleteChat.mutate(chat.id, {
      onSuccess: () => toast.success("Chat deleted"),
      onError: (err) =>
        toast.error("Delete failed", { description: err.message }),
    });
  };

  if (isRenaming) {
    return (
      <RowRenameInput
        projectId={projectId}
        chat={chat}
        onDone={onEndRename}
      />
    );
  }

  return (
    // `group` so the action icons can fade in on row hover. Using a div
    // (not DropdownMenuItem) so the icons can have their own click
    // handlers without triggering row navigation.
    <div
      className={cn(
        "group flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-accent",
        isCurrent && "bg-accent/40",
      )}
      onClick={() => navigate(`/projects/${projectId}/chat/${chat.id}`)}
    >
      <Check
        className={cn(
          "size-3.5 flex-shrink-0",
          isCurrent ? "opacity-100" : "opacity-0",
        )}
      />
      <span className="flex-1 truncate">{chat.title}</span>
      <div className="ml-auto flex flex-shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
        <RowIconButton
          label="Rename"
          onClick={(e) => {
            e.stopPropagation();
            onStartRename();
          }}
        >
          <Pencil className="size-3.5" />
        </RowIconButton>
        <RowIconButton
          label="Delete"
          destructive
          disabled={deleteChat.isPending}
          onClick={(e) => {
            e.stopPropagation();
            onDelete();
          }}
        >
          <Trash2 className="size-3.5" />
        </RowIconButton>
      </div>
    </div>
  );
}

function RowIconButton({
  label,
  onClick,
  children,
  destructive,
  disabled,
}: {
  label: string;
  onClick: (e: React.MouseEvent) => void;
  children: React.ReactNode;
  destructive?: boolean;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "inline-flex size-6 items-center justify-center rounded text-muted-foreground transition-colors hover:bg-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        destructive
          ? "hover:text-destructive"
          : "hover:text-foreground",
        disabled && "pointer-events-none opacity-50",
      )}
    >
      {children}
    </button>
  );
}

function RowRenameInput({
  projectId,
  chat,
  onDone,
}: {
  projectId: string;
  chat: Chat;
  onDone: () => void;
}) {
  const [draft, setDraft] = useState(chat.title);
  const rename = useRenameChat(projectId);
  const ref = useRef<HTMLInputElement>(null);

  // Autofocus + select-all on enter so the user can immediately overwrite
  // or position the caret with one keystroke.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.focus();
    el.select();
  }, []);

  const commit = () => {
    const next = draft.trim();
    onDone();
    if (!next || next === chat.title) return;
    rename.mutate(
      { chatId: chat.id, input: { title: next } },
      {
        onError: (err) =>
          toast.error("Rename failed", { description: err.message }),
      },
    );
  };

  return (
    <div
      // Eat clicks so clicking inside the input doesn't bubble to a
      // parent row navigation handler (and so the dropdown doesn't
      // close on outside-click misfires).
      onClick={(e) => e.stopPropagation()}
      className="px-2 py-1.5"
    >
      <input
        ref={ref}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commit();
          } else if (e.key === "Escape") {
            e.preventDefault();
            onDone();
          }
        }}
        className="w-full rounded bg-background px-2 py-1 text-sm outline-none ring-1 ring-ring"
      />
    </div>
  );
}
