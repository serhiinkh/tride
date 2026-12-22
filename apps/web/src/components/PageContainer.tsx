import { type ReactNode } from "react";

/**
 * Padded, max-width, scrollable wrapper for routes that aren't full-bleed
 * (everything except the chat tab). Lives outside AppShell so the chat can
 * own its own height calc and go edge-to-edge. The scrollbar gutter is always
 * reserved, so page headers start at the same place on every page.
 */
export function PageContainer({ children }: { children: ReactNode }) {
  return (
    <div className="scrollbar-thin scrollbar-stable h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-screen-xl p-6">{children}</div>
    </div>
  );
}
