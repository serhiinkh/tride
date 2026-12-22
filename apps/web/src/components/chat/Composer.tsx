import { ArrowUp, Check, ChevronDown, Square, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { type ChatMode } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  onSend: (content: string, mode: ChatMode, onAccepted: () => void) => void | boolean | Promise<boolean>;
  disabled: boolean;
  onStop?: () => void;
  isStopping?: boolean;
  onDraftChange?: (value: string) => void;
  clearAfterAcceptance?: number;
  conversationKey: string;
};

const MODE_LABEL: Record<ChatMode, string> = {
  standard: "Standard",
  thinking: "Thinking",
};

const MODE_DESCRIPTION: Record<ChatMode, string> = {
  standard: "Fast answers for everyday questions.",
  thinking: "Takes more time to reason before answering.",
};

/**
 * Chat composer styled like ChatGPT/Claude/Gemini: the textarea and send
 * button live inside a single rounded "bubble" container with a focus-within
 * ring, instead of being two separate widgets side-by-side. Auto-grows up to
 * ~6 lines; Enter sends, Shift/⌘/Ctrl+Enter inserts a newline.
 *
 * The mode dropdown sits inside the bubble (bottom-left). It's sticky for
 * the lifetime of the composer (i.e. per-chat in the current ChatView)
 * so the user can flip into Thinking once and have it stay on for the
 * conversation. Each send always carries the current mode.
 */
export function Composer({
  onSend,
  disabled,
  onStop,
  isStopping = false,
  onDraftChange,
  clearAfterAcceptance = 0,
  conversationKey,
}: Props) {
  const [value, setValue] = useState("");
  const [mode, setMode] = useState<ChatMode>("standard");
  const ref = useRef<HTMLTextAreaElement>(null);

  useEffect(() => onDraftChange?.(value), [value, onDraftChange]);

  const submitting = useRef(false);
  const previousConversation = useRef(conversationKey);
  useEffect(() => {
    const previous = previousConversation.current;
    const savedDraft = previous.endsWith("/draft") &&
      previous.split("/")[0] === conversationKey.split("/")[0];
    if (previous !== conversationKey && !savedDraft) {
      setValue("");
    }
    previousConversation.current = conversationKey;
  }, [conversationKey]);
  useEffect(() => {
    if (clearAfterAcceptance) setValue("");
  }, [clearAfterAcceptance]);

  // Auto-grow: reset height to recompute scrollHeight, then cap at ~6 lines.
  useEffect(() => {
    const ta = ref.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 192)}px`;
  }, [value]);

  const canSend = !disabled && value.trim().length > 0;
  const submit = async () => {
    if (!canSend || submitting.current) return;
    submitting.current = true;
    try {
      const submittedValue = value;
      await onSend(value.trim(), mode, () => {
        setValue((current) => current === submittedValue ? "" : current);
      });
    } finally {
      submitting.current = false;
    }
  };

  return (
    <div className="px-6 pb-4 pt-2">
      <div className="mx-auto max-w-prose">
        <div className="relative rounded-2xl border border-border bg-muted/30 transition-colors focus-within:border-ring/50 focus-within:bg-background">
          <textarea
            aria-label="Message"
            disabled={disabled}
            ref={ref}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => {
              // Enter sends; Shift/⌘/Ctrl+Enter falls through to the
              // textarea's default newline insertion. Ignore Enter while
              // an IME composition is in progress so picking a candidate
              // doesn't fire-and-send.
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.metaKey &&
                !e.ctrlKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder="Ask anything about this project's files…"
            rows={1}
            // pb-12 reserves room for the absolutely-positioned controls
            // so text never sits underneath them.
            className="block max-h-48 w-full resize-none bg-transparent px-4 pb-12 pt-3 text-base text-foreground placeholder:text-muted-foreground focus:outline-hidden"
          />

          {/* Mode picker — sticky per composer instance. */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                aria-label={`Mode: ${MODE_LABEL[mode]}`}
                title={MODE_DESCRIPTION[mode]}
                className={cn(
                  "absolute bottom-2 left-2 inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-1 text-xs transition-colors hover:bg-muted",
                  mode === "thinking"
                    ? "bg-primary/10 text-foreground"
                    : "bg-transparent text-muted-foreground",
                )}
              >
                <span>{MODE_LABEL[mode]}</span>
                <ChevronDown className="size-3 opacity-60" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-56">
              {(Object.keys(MODE_LABEL) as ChatMode[]).map((m) => {
                const selected = m === mode;
                return (
                  <DropdownMenuItem
                    key={m}
                    onSelect={() => setMode(m)}
                    className="flex items-start gap-2"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5 text-sm font-medium">
                        {MODE_LABEL[m]}
                        {selected && <Check className="size-3.5" />}
                      </div>
                      <div className="text-xs text-muted-foreground">
                        {MODE_DESCRIPTION[m]}
                      </div>
                    </div>
                  </DropdownMenuItem>
                );
              })}
            </DropdownMenuContent>
          </DropdownMenu>
          <button
            type="button"
            onClick={onStop ?? submit}
            disabled={onStop ? isStopping : !canSend}
            aria-label={onStop ? isStopping ? "Stopping generation" : "Stop generating" : "Send message"}
            title={onStop ? isStopping ? "Stopping…" : "Stop generating" : "Send (Enter)"}
            className={cn(
              "absolute bottom-2 right-2 flex size-8 items-center justify-center rounded-full transition-colors",
              (onStop || canSend)
                ? "bg-primary text-primary-foreground hover:bg-primary/90"
                : "cursor-not-allowed bg-muted-foreground/20 text-muted-foreground",
            )}
          >
            {onStop ? isStopping
              ? <Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />
              : <Square aria-hidden="true" className="size-3.5 fill-current" />
              : <ArrowUp className="size-4" />}
          </button>
        </div>
      </div>
    </div>
  );
}
