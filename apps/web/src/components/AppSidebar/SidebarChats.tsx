import { MessageSquarePlus, MoreVertical, Pencil, Trash2 } from "lucide-react";
import { useState } from "react";
import { NavLink, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  useChats,
  useCreateChat,
  useDeleteChat,
  useRenameChat,
} from "@/hooks/useChats";
import { type Chat } from "@/lib/api";
import { cn, formatRelative } from "@/lib/utils";

const ONE_DAY_MS = 24 * 60 * 60 * 1000;
const ONE_WEEK_MS = 7 * ONE_DAY_MS;

type Bucket = "Today" | "Yesterday" | "This week" | "Older";

function bucketFor(updatedAt: string): Bucket {
  const age = Date.now() - new Date(updatedAt).getTime();
  if (age < ONE_DAY_MS) return "Today";
  if (age < 2 * ONE_DAY_MS) return "Yesterday";
  if (age < ONE_WEEK_MS) return "This week";
  return "Older";
}

const BUCKET_ORDER: Bucket[] = ["Today", "Yesterday", "This week", "Older"];

/**
 * Chats section of the global sidebar. Renders nothing unless the user is on
 * a project route — outside a project there's no notion of "current project's
 * chats."
 */
export function SidebarChats() {
  const { projectId } = useParams<{ projectId: string }>();
  if (!projectId) return null;
  return <ChatsList projectId={projectId} />;
}

function ChatsList({ projectId }: { projectId: string }) {
  const chats = useChats(projectId);
  const createChat = useCreateChat(projectId);

  const onNewChat = () =>
    createChat.mutate(undefined, {
      onError: (err) =>
        toast.error("Could not start chat", { description: err.message }),
    });

  const grouped = groupByBucket(chats.data ?? []);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="px-3 pb-2 pt-1">
        <Button
          onClick={onNewChat}
          disabled={createChat.isPending}
          className="w-full justify-start"
          variant="outline"
          size="sm"
        >
          <MessageSquarePlus className="mr-2 h-3.5 w-3.5" />
          {createChat.isPending ? "Creating…" : "New chat"}
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {chats.isLoading ? (
          <SidebarSkeleton />
        ) : chats.isError ? (
          <p className="px-2 text-xs text-destructive">{chats.error.message}</p>
        ) : !chats.data || chats.data.length === 0 ? (
          <p className="px-2 text-xs text-muted-foreground">No chats yet.</p>
        ) : (
          <div className="space-y-3">
            {BUCKET_ORDER.filter((b) => grouped[b]?.length).map((bucket) => (
              <div key={bucket}>
                <div className="mb-1 px-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                  {bucket}
                </div>
                <div className="space-y-0.5">
                  {grouped[bucket]!.map((chat) => (
                    <ChatRow key={chat.id} chat={chat} projectId={projectId} />
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function ChatRow({ chat, projectId }: { chat: Chat; projectId: string }) {
  const navigate = useNavigate();
  const params = useParams<{ chatId?: string }>();
  const renameMutation = useRenameChat(projectId);
  const deleteMutation = useDeleteChat(projectId);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(chat.title);

  const onCommitRename = () => {
    const next = draft.trim();
    setEditing(false);
    if (!next || next === chat.title) {
      setDraft(chat.title);
      return;
    }
    renameMutation.mutate(
      { chatId: chat.id, input: { title: next } },
      {
        onError: (err) => {
          setDraft(chat.title);
          toast.error("Rename failed", { description: err.message });
        },
      },
    );
  };

  const onDelete = () => {
    deleteMutation.mutate(chat.id, {
      onSuccess: () => {
        toast.success("Chat deleted");
        if (params.chatId === chat.id) {
          navigate(`/projects/${projectId}/chat`);
        }
      },
      onError: (err) =>
        toast.error("Delete failed", { description: err.message }),
    });
  };

  if (editing) {
    return (
      <div className="px-2 py-1.5">
        <input
          autoFocus
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={onCommitRename}
          onKeyDown={(e) => {
            if (e.key === "Enter") onCommitRename();
            if (e.key === "Escape") {
              setDraft(chat.title);
              setEditing(false);
            }
          }}
          className="w-full rounded bg-background px-2 py-1 text-sm outline-none ring-1 ring-ring"
        />
      </div>
    );
  }

  return (
    <NavLink
      to={`/projects/${projectId}/chat/${chat.id}`}
      className={({ isActive }) =>
        cn(
          "group flex items-center gap-1 rounded px-2 py-1.5 text-sm transition-colors",
          isActive
            ? "bg-accent text-accent-foreground"
            : "text-muted-foreground hover:bg-accent/50 hover:text-foreground",
        )
      }
    >
      <span className="flex-1 truncate">{chat.title}</span>
      <span className="text-[10px] text-muted-foreground/60">
        {formatRelative(chat.updated_at)}
      </span>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6 opacity-0 transition-opacity group-hover:opacity-100 data-[state=open]:opacity-100"
            onClick={(e) => e.preventDefault()}
            aria-label="Chat actions"
          >
            <MoreVertical className="h-3.5 w-3.5" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-40">
          <DropdownMenuItem
            onSelect={() => {
              setDraft(chat.title);
              setEditing(true);
            }}
            className="gap-2"
          >
            <Pencil className="h-3.5 w-3.5" /> Rename
          </DropdownMenuItem>
          <DropdownMenuItem
            onSelect={onDelete}
            className="gap-2 text-destructive focus:text-destructive"
          >
            <Trash2 className="h-3.5 w-3.5" /> Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </NavLink>
  );
}

function SidebarSkeleton() {
  return (
    <div className="space-y-1.5 px-2">
      {Array.from({ length: 4 }).map((_, i) => (
        <div
          key={i}
          className="h-7 animate-pulse rounded bg-muted/30"
          style={{ animationDelay: `${i * 60}ms` }}
        />
      ))}
    </div>
  );
}

function groupByBucket(chats: Chat[]): Partial<Record<Bucket, Chat[]>> {
  const out: Partial<Record<Bucket, Chat[]>> = {};
  for (const chat of chats) {
    const bucket = bucketFor(chat.updated_at);
    (out[bucket] ??= []).push(chat);
  }
  return out;
}
