import { ArrowUp } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { cn } from "@/lib/utils";

type Props = {
  onSend: (content: string) => void;
  disabled: boolean;
};

/**
 * Chat composer styled like ChatGPT/Claude/Gemini: the textarea and send
 * button live inside a single rounded "bubble" container with a focus-within
 * ring, instead of being two separate widgets side-by-side. Auto-grows up to
 * ~6 lines; Enter sends, Shift/⌘/Ctrl+Enter inserts a newline.
 */
export function Composer({ onSend, disabled }: Props) {
  const [value, setValue] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);

  // Auto-grow: reset height to recompute scrollHeight, then cap at ~6 lines.
  useEffect(() => {
    const ta = ref.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 192)}px`;
  }, [value]);

  const canSend = !disabled && value.trim().length > 0;
  const submit = () => {
    if (!canSend) return;
    onSend(value.trim());
    setValue("");
  };

  return (
    <div className="px-6 pb-4 pt-2">
      <div className="mx-auto max-w-3xl">
        <div className="relative rounded-2xl border border-border bg-muted/30 transition-colors focus-within:border-ring/50 focus-within:bg-background">
          <textarea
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
            // pb-12 reserves room for the absolutely-positioned send button
            // so text never sits underneath it.
            className="block max-h-48 w-full resize-none bg-transparent px-4 pb-12 pt-3 text-sm text-foreground placeholder:text-muted-foreground focus:outline-none"
          />
          <button
            type="button"
            onClick={submit}
            disabled={!canSend}
            aria-label="Send message"
            title="Send (Enter)"
            className={cn(
              "absolute bottom-2 right-2 flex size-8 items-center justify-center rounded-full transition-colors",
              canSend
                ? "bg-primary text-primary-foreground hover:bg-primary/90"
                : "cursor-not-allowed bg-muted-foreground/20 text-muted-foreground",
            )}
          >
            <ArrowUp className="size-4" />
          </button>
        </div>
        <p className="mt-2 text-center text-[11px] text-muted-foreground">
          Enter to send · Shift+Enter for new line
        </p>
      </div>
    </div>
  );
}
