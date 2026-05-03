import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Composer } from "@/components/chat/Composer";
import { MessageList } from "@/components/chat/MessageList";
import { SourceDrawer } from "@/components/chat/SourceDrawer";
import { useChat, useRenameChat, useStreamMessage } from "@/hooks/useChats";
import { type Citation } from "@/lib/api";

export function ChatView() {
  const { projectId, chatId } = useParams<{ projectId: string; chatId: string }>();
  const chat = useChat(projectId, chatId);
  const stream = useStreamMessage(projectId!, chatId!);
  const rename = useRenameChat(projectId!);

  const [editingTitle, setEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState("");
  const [activeCitation, setActiveCitation] = useState<{ citation: Citation; index: number } | null>(null);

  // Surface stream errors via toast; clear handled via the hook setting
  // `error` back to null on next send.
  useEffect(() => {
    if (stream.error) {
      toast.error("Couldn't send message", { description: stream.error.message });
    }
  }, [stream.error]);

  const onSend = (content: string) => {
    void stream.send(content);
  };

  if (chat.isLoading) {
    return (
      <div className="flex h-full flex-col">
        <div className="border-b border-border px-6 py-3">
          <div className="h-6 w-48 animate-pulse rounded bg-muted/30" />
        </div>
        <div className="flex-1 animate-pulse bg-muted/10" />
      </div>
    );
  }

  if (chat.isError || !chat.data) {
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <p className="text-sm text-destructive">
          {chat.error?.status === 404
            ? "Chat not found."
            : chat.error?.message ?? "Failed to load chat"}
        </p>
      </div>
    );
  }

  const onCommitRename = () => {
    const next = titleDraft.trim();
    setEditingTitle(false);
    if (!next || next === chat.data.chat.title) return;
    rename.mutate(
      { chatId: chatId!, input: { title: next } },
      {
        onError: (err) =>
          toast.error("Rename failed", { description: err.message }),
      },
    );
  };

  return (
    <div className="flex h-full flex-col">
      <div className="border-b border-border px-6 py-3">
        {editingTitle ? (
          <input
            autoFocus
            value={titleDraft}
            onChange={(e) => setTitleDraft(e.target.value)}
            onBlur={onCommitRename}
            onKeyDown={(e) => {
              if (e.key === "Enter") onCommitRename();
              if (e.key === "Escape") setEditingTitle(false);
            }}
            className="w-full rounded bg-background px-1 text-base font-medium outline-none ring-1 ring-ring"
          />
        ) : (
          <button
            type="button"
            onClick={() => {
              setTitleDraft(chat.data.chat.title);
              setEditingTitle(true);
            }}
            className="rounded px-1 text-left text-base font-medium hover:bg-accent/50"
            title="Click to rename"
          >
            {chat.data.chat.title}
          </button>
        )}
      </div>

      <MessageList
        messages={chat.data.messages}
        isStreaming={stream.isStreaming}
        streamingText={stream.streamingText}
        onCiteClick={(message, i) => {
          const c = message.citations?.[i];
          if (c) setActiveCitation({ citation: c, index: i + 1 });
        }}
      />

      <Composer onSend={onSend} disabled={stream.isStreaming} />

      <SourceDrawer
        citation={activeCitation?.citation ?? null}
        index={activeCitation?.index ?? null}
        open={!!activeCitation}
        onOpenChange={(o) => {
          if (!o) setActiveCitation(null);
        }}
      />
    </div>
  );
}
