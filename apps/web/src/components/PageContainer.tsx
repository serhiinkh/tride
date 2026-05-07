import { type ReactNode } from "react";

/**
 * Padded, max-width, scrollable wrapper for routes that aren't full-bleed
 * (everything except the chat tab). Lives outside AppShell so the chat can
 * own its own height calc and go edge-to-edge.
 */
export function PageContainer({ children }: { children: ReactNode }) {
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto w-full max-w-screen-xl p-6">{children}</div>
    </div>
  );
}
