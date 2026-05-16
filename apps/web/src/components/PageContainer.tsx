import { type ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * Padded, max-width, scrollable wrapper for routes that aren't full-bleed
 * (everything except the chat tab). Lives outside AppShell so the chat can
 * own its own height calc and go edge-to-edge.
 */
export function PageContainer({
  children,
  className,
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("h-full overflow-y-auto", className)}>
      <div className="mx-auto w-full max-w-screen-xl p-6">{children}</div>
    </div>
  );
}
