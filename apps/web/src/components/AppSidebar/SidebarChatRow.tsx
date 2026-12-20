import { MoreHorizontal } from "lucide-react";
import { useId, useRef, useState } from "react";
import { NavLink, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Field, FieldGroup } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useDeleteChat, useRenameChat } from "@/hooks/useChats";
import type { Chat } from "@/lib/api";
import { cn } from "@/lib/utils";

export function SidebarChatRow({ projectId, chat }: { projectId: string; chat: Chat }) {
  const { chatId } = useParams<{ chatId: string }>();
  const navigate = useNavigate();
  const rename = useRenameChat(projectId);
  const remove = useDeleteChat(projectId);
  const [action, setAction] = useState<"rename" | "delete" | null>(null);
  const [title, setTitle] = useState(chat.title);
  const titleId = useId();
  const errorId = useId();
  const actionButton = useRef<HTMLButtonElement>(null);
  const pending = rename.isPending || remove.isPending;

  const save = async () => {
    const next = title.trim();
    if (!next || next === chat.title || pending) return;
    try {
      await rename.mutateAsync({ chatId: chat.id, input: { title: next } });
      setAction(null);
    } catch {
      // Keep the dialog and draft open; the mutation error is shown below.
    }
  };

  const deleteChat = async () => {
    if (pending) return;
    try {
      await remove.mutateAsync(chat.id);
      // Wait for success: a failed delete must leave the current chat open.
      // The hook removes the chat from the cached list before this redirect.
      if (chatId === chat.id) navigate(`/projects/${projectId}/chat`, { replace: true });
      toast.success("Chat deleted");
      setAction(null);
    } catch {
      // Retain the confirmation and show the error so the user can retry.
    }
  };

  const error = action === "rename" ? rename.error : remove.error;

  return (
    <li className="group relative">
      <NavLink
        to={`/projects/${projectId}/chat/${chat.id}`}
        end
        title={chat.title}
        className={({ isActive }) => cn(
          "block truncate rounded py-2 pl-2 pr-10 text-sm transition-colors focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring",
          isActive ? "bg-accent text-accent-foreground" : "text-muted-foreground hover:bg-accent/50 hover:text-foreground",
        )}
      >
        {chat.title}
      </NavLink>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            ref={actionButton}
            variant="ghost"
            size="icon"
            className="absolute right-1 top-1 size-7 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 data-[state=open]:opacity-100 [@media(hover:none)]:opacity-100"
            aria-label={`Actions for ${chat.title}`}
          >
            <MoreHorizontal aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start">
          <DropdownMenuGroup>
            <DropdownMenuItem onSelect={() => {
              setTitle(chat.title);
              rename.reset();
              setAction("rename");
            }}>
              Rename
            </DropdownMenuItem>
            <DropdownMenuItem destructive onSelect={() => {
              remove.reset();
              setAction("delete");
            }}>
              Delete
            </DropdownMenuItem>
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={action !== null} onOpenChange={(open) => {
        if (!open && !pending) setAction(null);
      }}>
        <DialogContent
          className="sm:max-w-md"
          role={action === "delete" ? "alertdialog" : "dialog"}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            actionButton.current?.focus();
          }}
        >
          <DialogHeader>
            <DialogTitle>{action === "rename" ? "Rename chat" : "Delete chat?"}</DialogTitle>
            <DialogDescription>
              {action === "rename"
                ? "Give this conversation a name that's easy to find."
                : `This permanently deletes “${chat.title}” and its messages. This cannot be undone.`}
            </DialogDescription>
          </DialogHeader>
          <form className="flex flex-col gap-6" onSubmit={(event) => {
            event.preventDefault();
            if (action === "rename") void save();
          }}>
            {action === "rename" && (
              <FieldGroup>
                <Field data-invalid={rename.isError || undefined}>
                  <Label htmlFor={titleId}>Chat name</Label>
                  <Input id={titleId} value={title} onChange={(event) => setTitle(event.target.value)}
                    maxLength={255} required disabled={pending}
                    aria-invalid={rename.isError} aria-describedby={error ? errorId : undefined}
                    onFocus={(event) => event.target.select()} />
                </Field>
              </FieldGroup>
            )}
            {error && <p id={errorId} role="alert" className="text-sm text-destructive">{error.message}</p>}
            <DialogFooter>
              <Button type="button" variant="ghost" disabled={pending} onClick={() => setAction(null)}>Cancel</Button>
              {action === "rename" ? (
                <Button type="submit" disabled={pending || !title.trim() || title.trim() === chat.title}>
                  {rename.isPending ? "Saving…" : "Save changes"}
                </Button>
              ) : (
                <Button type="button" variant="destructive" disabled={pending} onClick={() => void deleteChat()}>
                  {remove.isPending ? "Deleting…" : "Delete chat"}
                </Button>
              )}
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </li>
  );
}
