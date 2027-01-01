import * as Popover from "@radix-ui/react-popover";
import { type PointerEvent, type ReactNode, useEffect, useRef, useState } from "react";

import { DocumentText } from "@/components/DocumentText";
import type { Citation, CitationCheck } from "@/lib/api";
import { isAvailable, readableDates, textName, UNAVAILABLE_SOURCE } from "@/lib/citations";

const OPEN_DELAY_MS = 300;
/** Long enough to move the mouse from the badge into the card. */
const CLOSE_DELAY_MS = 200;

/** Shows the cited text while the mouse is over a badge, so a claim can be read in its
 *  context without leaving the answer. The badge's click opens the source panel, which is
 *  also the way in for keyboards and touch. */
export function SourceCard({
  citation,
  check,
  children,
}: {
  citation: Citation;
  check?: CitationCheck;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const timer = useRef<number>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const change = (next: boolean, delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setOpen(next), delay);
  };
  const hover = {
    onPointerEnter: (event: PointerEvent) => {
      if (event.pointerType === "mouse") change(true, open ? 0 : OPEN_DELAY_MS);
    },
    onPointerLeave: () => change(false, CLOSE_DELAY_MS),
  };

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Anchor asChild>
        <span className="inline-flex" onClick={() => change(false, 0)} {...hover}>
          {children}
        </span>
      </Popover.Anchor>
      <Popover.Portal>
        <Popover.Content
          {...hover}
          side="bottom"
          sideOffset={6}
          collisionPadding={12}
          aria-label={`Cited text from ${citation.filename}`}
          // The person is reading, so the keyboard stays where it was.
          onOpenAutoFocus={(event) => event.preventDefault()}
          onCloseAutoFocus={(event) => event.preventDefault()}
          className="z-50 flex max-h-[var(--radix-popover-content-available-height)] w-[32rem] max-w-[calc(100vw-1.5rem)] flex-col overflow-hidden rounded-lg border bg-popover text-popover-foreground shadow-md outline-hidden animate-in fade-in-0"
        >
          <CitedText citation={citation} check={check} />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

function CitedText({ citation, check }: { citation: Citation; check?: CitationCheck }) {
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = scroller.current;
    const mark = box?.querySelector("mark");
    // Scrolls only the card. `scrollIntoView` would also move the chat. The box needs its own
    // maximum height for this, because the card's is not known yet when it opens.
    if (box && mark) {
      const above = mark.getBoundingClientRect().top - box.getBoundingClientRect().top;
      box.scrollTop += above - box.clientHeight / 3;
    }
  }, []);

  return (
    <>
      <div className="shrink-0 border-b px-4 py-2.5 text-sm">
        <p className="font-medium [overflow-wrap:anywhere]">
          {citation.filename}
          {citation.page_no != null && (
            <span className="font-normal text-muted-foreground"> · Page {citation.page_no}</span>
          )}
        </p>
        {citation.dates && <p className="text-xs text-muted-foreground">{readableDates(citation.dates)}</p>}
      </div>
      <div ref={scroller} className="scrollbar-thin max-h-80 min-h-0 overflow-y-auto overscroll-contain px-4 py-3">
        {check?.supported === false && (
          <p className="mb-3 text-sm">
            <strong className="font-medium">Not confirmed.</strong> Compare the text with this claim.
          </p>
        )}
        {isAvailable(citation) ? (
          <DocumentText filename={textName(citation)} content={citation.content} quote={check?.quote} size="base" />
        ) : (
          <p className="text-sm text-muted-foreground">{UNAVAILABLE_SOURCE}</p>
        )}
      </div>
    </>
  );
}
