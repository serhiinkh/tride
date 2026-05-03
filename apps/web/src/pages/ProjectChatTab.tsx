import { Outlet } from "react-router-dom";

/**
 * Chat tab chrome: a bordered panel that fills the available height. The
 * chats list lives in the AppSidebar now, so this tab is just the active
 * chat (or empty state) rendered into the Outlet.
 *
 * Height = viewport minus AppShell padding (p-6 ≈ 48px) and the project
 * header + tabs (~120px). Calc'd here to keep the chat surface scrollable
 * independently of the page.
 */
export function ProjectChatTab() {
  return (
    <div className="flex h-[calc(100vh-14rem)] overflow-hidden rounded-lg border border-border bg-background">
      <Outlet />
    </div>
  );
}
