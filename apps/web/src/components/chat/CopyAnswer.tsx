import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";

/** Copies an answer as Markdown. */
export function CopyAnswer({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 2000);
    return () => window.clearTimeout(timer);
  }, [copied]);

  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      toast.error("Could not copy the answer");
    }
  };

  const label = copied ? "Copied" : "Copy answer";
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="-mt-1 size-7 text-muted-foreground"
      aria-label={label}
      title={label}
      onClick={() => void onCopy()}
    >
      {copied ? <Check aria-hidden="true" className="size-3.5" /> : <Copy aria-hidden="true" className="size-3.5" />}
    </Button>
  );
}
