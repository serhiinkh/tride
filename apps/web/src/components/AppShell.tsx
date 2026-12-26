import { useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { AppSidebar } from "@/components/AppSidebar";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { SideDrawer } from "@/components/SideDrawer";
import { useMediaQuery } from "@/hooks/useMediaQuery";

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
 * sidebar can collapse to an icon rail via its toggle; preference is
 * persisted in localStorage so it sticks across reloads.
 *
 * On small screens the rail always stays and the full sidebar opens over the
 * page until the next navigation. That never touches the saved preference.
 */
export function AppShell() {
  const [sidebarOpen, setSidebarOpen] = useState<boolean>(readStoredOpen);

  const isSmallScreen = useMediaQuery("(max-width: 767px)");
  const location = useLocation();
  // The page the drawer was opened on. Any navigation changes the key and closes it.
  const [drawerPage, setDrawerPage] = useState<string | null>(null);

  useEffect(() => {
    try {
      localStorage.setItem(SIDEBAR_KEY, sidebarOpen ? "true" : "false");
    } catch {
      // best-effort persistence
    }
  }, [sidebarOpen]);

  return (
    <div className="flex h-screen overflow-hidden bg-background text-foreground">
      {isSmallScreen ? (
        <>
          <AppSidebar open={false} onToggle={() => setDrawerPage(location.key)} />
          <SideDrawer
            open={drawerPage === location.key}
            onClose={() => setDrawerPage(null)}
            side="left"
            title="Sidebar"
            description="Switch projects, open pages and chats."
          >
            <AppSidebar open onToggle={() => setDrawerPage(null)} />
          </SideDrawer>
        </>
      ) : (
        <AppSidebar open={sidebarOpen} onToggle={() => setSidebarOpen((o) => !o)} />
      )}
      <main className="min-w-0 flex-1 overflow-hidden">
        <ErrorBoundary resetKey={location.pathname}>
          <Outlet />
        </ErrorBoundary>
      </main>
    </div>
  );
}
