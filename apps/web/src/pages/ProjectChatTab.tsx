import { Outlet } from "react-router-dom";

import { ChatSidebar } from "@/components/chat/ChatSidebar";

/**
 * Two-column layout for the chat tab: persistent sidebar on the left, the
 * active chat (or empty state) renders into the Outlet on the right.
 *
 * Height is bounded so the inner panes can scroll independently. We pin the
 * chat surface to the viewport minus the AppShell header (h-14) and the
 * project tabs above (~120px); calc'd directly here to avoid threading height
 * props through every parent.
 */
export function ProjectChatTab() {
  return (
    <div className="flex h-[calc(100vh-14rem)] overflow-hidden rounded-lg border border-border bg-background">
      <ChatSidebar />
      <main className="flex flex-1 flex-col overflow-hidden">
        <Outlet />
      </main>
    </div>
  );
}
