import { Outlet } from "react-router-dom";

import { AppSidebar } from "@/components/AppSidebar";

/**
 * Logged-in app layout: persistent left sidebar + main content area.
 * The sidebar (project switcher, chats, user menu, theme) replaces the
 * top header that used to live here.
 */
export function AppShell() {
  return (
    <div className="flex h-screen overflow-hidden bg-background text-foreground">
      <AppSidebar />
      <main className="flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-screen-xl p-6">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
