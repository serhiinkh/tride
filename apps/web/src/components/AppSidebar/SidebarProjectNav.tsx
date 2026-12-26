import {
  LayoutDashboard,
  FileText,
} from "lucide-react";
import { NavLink, useParams } from "react-router-dom";

import { RailTooltip } from "@/components/AppSidebar/RailTooltip";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "files", label: "Context", Icon: FileText },
  { to: "dashboard", label: "Dashboard", Icon: LayoutDashboard },
] as const;

/**
 * Per-project nav rendered between the project switcher and the chats list
 * in the global sidebar. Renders nothing outside a project route, so on
 * /projects the sidebar shows just brand + switcher + user menu.
 */
export function SidebarProjectNav({ collapsed = false }: { collapsed?: boolean }) {
  const { projectId } = useParams<{ projectId: string }>();
  if (!projectId) return null;

  if (collapsed) {
    return (
      <nav aria-label="Project" className="flex shrink-0 flex-col gap-1">
        {NAV.map(({ to, label, Icon }) => (
          <RailTooltip key={to} label={label}>
            {/* A string className: the tooltip trigger cannot merge a function. */}
            <NavLink
              to={`/projects/${projectId}/${to}`}
              aria-label={label}
              className="flex size-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent/50 hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:bg-accent aria-[current=page]:text-accent-foreground"
            >
              <Icon aria-hidden="true" className="size-4" />
            </NavLink>
          </RailTooltip>
        ))}
      </nav>
    );
  }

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
