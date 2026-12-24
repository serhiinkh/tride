import * as DialogPrimitive from "@radix-ui/react-dialog";
import { useRef, type ReactNode } from "react";

import { Dialog, DialogDescription, DialogOverlay, DialogPortal, DialogTitle } from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

type Props = {
  open: boolean;
  onClose: () => void;
  side: "left" | "right";
  /** Read by screen readers only. */
  title: string;
  description: string;
  children: ReactNode;
};

/** A side panel over the page, for small screens. Closes with Escape or a tap outside. */
export function SideDrawer({ open, onClose, side, title, description, children }: Props) {
  const openedFrom = useRef<Element | null>(null);

  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogPortal>
        <DialogOverlay />
        <DialogPrimitive.Content
          className={cn(
            "fixed inset-y-0 z-50 overflow-hidden bg-background shadow-lg outline-hidden duration-200 data-[state=open]:animate-in data-[state=closed]:animate-out motion-reduce:animate-none",
            side === "left"
              ? "left-0 max-w-[calc(100vw-2rem)] data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left"
              : "right-0 w-full data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right sm:max-w-md",
          )}
          onOpenAutoFocus={() => {
            openedFrom.current = document.activeElement;
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            if (openedFrom.current instanceof HTMLElement) openedFrom.current.focus();
          }}
        >
          <DialogTitle className="sr-only">{title}</DialogTitle>
          <DialogDescription className="sr-only">{description}</DialogDescription>
          {children}
        </DialogPrimitive.Content>
      </DialogPortal>
    </Dialog>
  );
}
