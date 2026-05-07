import { Outlet } from "react-router-dom";

/**
 * Two-panel chat surface: the active chat (or empty state) plus an optional
 * citation panel rendered by ChatView. The chat list lives in the title
 * dropdown, so there's no left panel here.
 *
 * `h-full` works because AppShell's main is already height-constrained to
 * the viewport (no padding around it any more).
 */
export function ProjectChatTab() {
  return (
    <div className="flex h-full overflow-hidden">
      <Outlet />
    </div>
  );
}
