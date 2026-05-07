import { useEffect, useState } from "react";
import { Outlet } from "react-router-dom";

import { AppSidebar } from "@/components/AppSidebar";

const SIDEBAR_KEY = "tride-sidebar-open";

function readStoredOpen(): boolean {
  try {
    const v = localStorage.getItem(SIDEBAR_KEY);
    if (v === "false") return false;
  } catch {
    // localStorage unavailable; fall through to default.
  }
  return true;
}

/**
 * Logged-in app layout: persistent left sidebar + main content area. The
 * sidebar can collapse to a thin strip via its toggle; preference is
 * persisted in localStorage so it sticks across reloads.
 */
export function AppShell() {
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(readStoredOpen);

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_KEY, sidebarOpen ? "true" : "false");
    } catch {
      // best-effort persistence
    }
  }, [sidebarOpen]);

  return (
    <div className="flex h-screen overflow-hidden bg-background text-foreground">
      <AppSidebar open={sidebarOpen} onToggle={() => setSidebarOpen((o) => !o)} />
      <main className="min-w-0 flex-1 overflow-hidden">
        <Outlet />
      </main>
    </div>
  );
}
