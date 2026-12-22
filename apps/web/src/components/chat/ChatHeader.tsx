/** Conversation management lives in the sidebar; the header keeps its title,
 * centered over the message column (`max-w-prose` depends on the font size, so
 * it sits on a wrapper with the same base size as the messages). */
export function ChatHeader({ title }: { title: string }) {
  return (
    <header className="flex h-12 shrink-0 items-center border-b border-border px-6">
      <div className="mx-auto w-full max-w-prose">
        <h1 className="truncate text-center text-sm font-medium" title={title}>{title}</h1>
      </div>
    </header>
  );
}
