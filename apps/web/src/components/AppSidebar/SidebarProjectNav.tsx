import {
  LayoutDashboard,
  FileText,
  MessageSquare,
  Settings as SettingsIcon,
  Users,
} from "lucide-react";
import { NavLink, useParams } from "react-router-dom";

import { cn } from "@/lib/utils";

const NAV = [
  { to: "dashboard", label: "Dashboard", Icon: LayoutDashboard },
  { to: "files", label: "Data", Icon: FileText },
  { to: "chat", label: "Chat", Icon: MessageSquare },
  { to: "members", label: "Members", Icon: Users },
  { to: "settings", label: "Settings", Icon: SettingsIcon },
] as const;

/**
 * Per-project nav rendered between the project switcher and the chats list
 * in the global sidebar. Renders nothing outside a project route, so on
 * /projects the sidebar shows just brand + switcher + user menu.
 */
export function SidebarProjectNav() {
  const { projectId } = useParams<{ projectId: string }>();
  if (!projectId) return null;

  return (
    <nav className="flex flex-col gap-0.5 px-2 pb-2 pt-1">
      {NAV.map(({ to, label, Icon }) => (
        <NavLink
          key={to}
          to={`/projects/${projectId}/${to}`}
          className={({ isActive }) =>
            cn(
              "flex items-center gap-2 rounded px-2 py-1.5 text-sm transition-colors",
              isActive
                ? "bg-accent text-accent-foreground"
                : "text-muted-foreground hover:bg-accent/50 hover:text-foreground",
            )
          }
        >
          <Icon className="size-4" />
          <span>{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}
