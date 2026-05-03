import { FileText } from "lucide-react";

import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { type Citation } from "@/lib/api";

type Props = {
  citation: Citation | null;
  /** 1-based number to show in the header so it matches the inline [N] ref. */
  index: number | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/**
 * Right-side drawer showing the cited chunk that grounded an assistant turn.
 * The full file viewer is a future increment — this drawer just shows the
 * exact text the LLM was given, with provenance.
 */
export function SourceDrawer({ citation, index, open, onOpenChange }: Props) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 sm:max-w-lg">
        {citation && (
          <>
            <SheetHeader className="border-b border-border pb-4">
              <SheetTitle className="flex items-center gap-2">
                {index !== null && (
                  <span className="rounded bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
                    [{index}]
                  </span>
                )}
                <FileText className="h-4 w-4 text-muted-foreground" />
                <span className="break-all">{citation.filename}</span>
              </SheetTitle>
              <SheetDescription className="flex items-center gap-2 text-xs">
                {citation.page_no != null && <span>page {citation.page_no}</span>}
                {citation.page_no != null && <span>·</span>}
                <span>relevance {citation.score.toFixed(2)}</span>
              </SheetDescription>
            </SheetHeader>

            <div className="flex-1 overflow-y-auto pt-4">
              <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-foreground">
                {citation.content}
              </pre>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
