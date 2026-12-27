import { Pencil } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { AssistantMarkdown } from "@/components/chat/AssistantMarkdown";
import { CopyAnswer } from "@/components/chat/CopyAnswer";
import { FileDraftCard } from "@/components/chat/FileDraftCard";
import { FileProposalCard } from "@/components/chat/FileProposalCard";
import {
  ToolCallStrip,
  type ToolStripItem,
} from "@/components/chat/ToolCallStrip";
import { Button } from "@/components/ui/button";
import { type ChatMessage, type Citation } from "@/lib/api";
import { withoutCitations } from "@/lib/citations";
import { suggestedChanges } from "@/lib/suggestedChanges";

type Props = {
  projectId: string;
  message: ChatMessage;
  /** Called when the user clicks an inline numbered citation badge.
   *  Index is 0-based into `message.citations`. */
  onCiteClick?: (index: number, marker?: number) => void;
  onSourceClick?: (source: Citation, truncated: boolean) => void;
  /** Called when the user saves an edit on this user-role message. The
   *  parent truncates the chat from this message and streams the new
   *  content as a fresh turn. Undefined = no edit affordance shown. */
  onEdit?: (messageId: string, newContent: string) => void;
};

export function MessageBubble({ projectId, message, onCiteClick, onSourceClick, onEdit }: Props) {
  const isUser = message.role === "user";
  const citations = message.citations ?? [];
  const [editing, setEditing] = useState(false);
  // Persisted agent activity from the assistant message. Already-completed
  // tool calls render as static pills (`summary` is filled in).
  const toolEvents: ToolStripItem[] =
    !isUser && message.tool_events
      ? message.tool_events.map((e) => ({
          id: e.id,
          name: e.name,
          arguments: e.arguments,
          summary: e.summary,
          result: e.result,
          // Persisted messages are by definition finished — never show
          // a thought pill as still in flight on a saved message.
          thoughtComplete: e.name === "thought" ? true : undefined,
        }))
      : [];

  if (isUser && editing && onEdit) {
    return (
      <UserMessageEditor
        initialContent={message.content}
        onCancel={() => setEditing(false)}
        onSave={(newContent) => {
          setEditing(false);
          onEdit(message.id, newContent);
        }}
      />
    );
  }

  if (!isUser) {
    const changes = suggestedChanges(message.tool_events ?? []);
    return (
      <div className="flex flex-col gap-2">
        {(toolEvents.length > 0 || message.status === "stopped") && <ToolCallStrip items={toolEvents} isStopped={message.status === "stopped"} files={citations} onSourceClick={onSourceClick} />}
        <AssistantMarkdown
          content={message.content}
          citations={citations}
          onCiteClick={onCiteClick}
        />
        {message.content.trim() && (
          <CopyAnswer text={withoutCitations(message.content, citations.length)} />
        )}
        {(message.tool_events ?? []).map(({ id, result }) =>
          result?.draft ? (
            <FileDraftCard
              key={id}
              projectId={projectId}
              chatId={message.chat_id}
              messageId={message.id}
              eventId={id}
              draft={result.draft}
            />
          ) : null,
        )}
        {/* Only on saved answers. The suggestion is stored together with the answer. */}
        {changes.map((change) => (
          <FileProposalCard
            key={change.suggested_update_id}
            projectId={projectId}
            proposal={change}
            collapsed={changes.length > 1}
          />
        ))}
      </div>
    );
  }

  // User message: bubble right-aligned, with the edit affordance on
  // its LEFT side (icon-only, hover-only). Centred vertically with
  // the bubble so it doesn't sit awkwardly at top/bottom.
  return (
    <div className="group flex items-center justify-end gap-2">
      {onEdit && (
        <button
          type="button"
          onClick={() => setEditing(true)}
          className="inline-flex size-7 shrink-0 items-center justify-center rounded text-muted-foreground opacity-0 transition-opacity hover:bg-muted hover:text-foreground focus-visible:opacity-100 focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring group-hover:opacity-100"
          aria-label="Edit message"
          title="Edit message"
        >
          <Pencil className="size-3.5" />
        </button>
      )}
      <div className="inline-block max-w-full whitespace-pre-wrap break-words rounded-lg bg-muted px-3.5 py-2 text-base text-foreground">
        {message.content}
      </div>
    </div>
  );
}

function UserMessageEditor({
  initialContent,
  onCancel,
  onSave,
}: {
  initialContent: string;
  onCancel: () => void;
  onSave: (newContent: string) => void;
}) {
  const [text, setText] = useState(initialContent);
  const ref = useRef<HTMLTextAreaElement>(null);

  // Autofocus + put caret at end when entering edit mode.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.focus();
    el.setSelectionRange(el.value.length, el.value.length);
    // Auto-grow to fit the prefilled content.
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, []);

  const trimmed = text.trim();
  const dirty = trimmed.length > 0 && trimmed !== initialContent.trim();

  return (
    <div className="flex flex-row-reverse">
      <div className="flex w-full flex-col gap-2">
        <textarea
          ref={ref}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            // Auto-grow as the user types.
            e.target.style.height = "auto";
            e.target.style.height = `${e.target.scrollHeight}px`;
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.preventDefault();
              onCancel();
            } else if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && dirty) {
              e.preventDefault();
              onSave(trimmed);
            }
          }}
          rows={2}
          className="w-full resize-none rounded-lg border bg-background px-3.5 py-2 text-base text-foreground shadow-xs focus:outline-hidden focus:ring-2 focus:ring-ring"
          aria-label="Edit message"
        />
        <div className="flex items-center justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
          <Button
            size="sm"
            onClick={() => onSave(trimmed)}
            disabled={!dirty}
          >
            Update
          </Button>
        </div>
      </div>
    </div>
  );
}

/**
 * In-progress assistant turn rendered while tokens stream in. Renders
 * the accumulated text through markdown so headings, bullets, and
 * **bold** look right as soon as they arrive — instead of showing the
 * raw `*` / `#` characters and only formatting after the stream ends.
 *
 * Citations may arrive partway through the stream (after each `search`
 * tool call). When present, `[N]` markers in the text resolve to live
 * clickable badges immediately. Markers without a corresponding
 * citation stay as plain text until their entry appears.
 *
 * `toolEvents` (when present) renders the agent's in-flight tool-call
 * strip above the text — what the user sees while the agent
 * researches before producing the final answer.
 */
export function StreamingBubble({
  chunks,
  toolEvents,
  citations,
  onCiteClick,
  onSourceClick,
}: {
  chunks: string[];
  toolEvents?: ToolStripItem[];
  citations?: Citation[];
  onCiteClick?: (index: number) => void;
  onSourceClick?: (source: Citation, truncated: boolean) => void;
}) {
  const text = chunks.join("");
  const hasText = text.length > 0;
  return (
    <div className="flex flex-col gap-2">
      <ToolCallStrip items={toolEvents ?? []} isStreaming hasText={hasText} files={citations} onSourceClick={onSourceClick} />
      {hasText && (
        <AssistantMarkdown
          content={text}
          citations={citations ?? []}
          onCiteClick={onCiteClick}
        />
      )}
    </div>
  );
}
