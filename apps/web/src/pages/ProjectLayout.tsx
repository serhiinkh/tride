import { Outlet } from "react-router-dom";

/**
 * Per-project layout. Tabs (Chat / Files / Members / Settings) are in the
 * sidebar, the project name is in the project switcher in the sidebar, and
 * each per-tab page owns its own header. So this layout is just the Outlet —
 * no shared chrome to add. Kept around so the router still has a stable
 * mount point for future per-project providers.
 */
export function ProjectLayout() {
  return <Outlet />;
}
