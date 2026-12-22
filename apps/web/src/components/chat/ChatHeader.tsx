import { type Chat } from "@/lib/api";

/** Conversation management lives in the sidebar; the header keeps its title. */
export function ChatHeader({ chat }: { chat: Chat }) {
  return (
    <header className="flex h-12 shrink-0 items-center border-b border-border px-6">
      <h1 className="min-w-0 truncate text-sm font-medium" title={chat.title}>{chat.title}</h1>
    </header>
  );
}
