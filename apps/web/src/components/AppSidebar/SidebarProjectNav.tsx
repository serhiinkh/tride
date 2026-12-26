import {
  FilePen,
  FileText,
  LayoutDashboard,
  Settings,
} from "lucide-react";
import { NavLink, useParams } from "react-router-dom";

import { RailTooltip } from "@/components/AppSidebar/RailTooltip";
import { useSuggestedUpdates } from "@/hooks/useSuggestedUpdates";
import { cn } from "@/lib/utils";

const NAV = [
  { to: "files", label: "Context", Icon: FileText },
  { to: "suggestions", label: "Suggestions", Icon: FilePen },
  { to: "dashboard", label: "Dashboard", Icon: LayoutDashboard },
  { to: "settings", label: "Settings", Icon: Settings },
] as const;

/**
 * Per-project nav rendered between the project switcher and the chats list
 * in the global sidebar. Renders nothing outside a project route, so on
 * /projects the sidebar shows just brand + switcher + user menu.
 */
export function SidebarProjectNav({ collapsed = false }: { collapsed?: boolean }) {
  const { projectId } = useParams<{ projectId: string }>();
  const waiting = useSuggestedUpdates(projectId, "open").data?.length ?? 0;
  if (!projectId) return null;

  const nav = NAV.map((item) => ({ ...item, count: item.to === "suggestions" ? waiting : 0 }));

  if (collapsed) {
    return (
      <nav aria-label="Project" className="flex shrink-0 flex-col gap-1">
        {nav.map(({ to, label, Icon, count }) => (
          <RailTooltip key={to} label={count ? `${label}, ${count} open` : label}>
            {/* A string className: the tooltip trigger cannot merge a function. */}
            <NavLink
              to={`/projects/${projectId}/${to}`}
              aria-label={count ? `${label}, ${count} open` : label}
              className="relative flex size-8 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-accent/50 hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring aria-[current=page]:bg-accent aria-[current=page]:text-accent-foreground"
            >
              <Icon aria-hidden="true" className="size-4" />
              {count > 0 && (
                <span aria-hidden="true" className="absolute right-1 top-1 size-1.5 rounded-full bg-primary" />
              )}
            </NavLink>
          </RailTooltip>
        ))}
      </nav>
    );
  }

  return (
    <nav className="flex flex-col gap-0.5 px-2 pb-2 pt-1">
      {nav.map(({ to, label, Icon, count }) => (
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
          {count > 0 && (
            <span className="ml-auto inline-flex h-5 min-w-5 items-center justify-center rounded-full bg-primary px-1.5 text-xs font-medium tabular-nums text-primary-foreground">
              {count}
              <span className="sr-only"> open</span>
            </span>
          )}
        </NavLink>
      ))}
    </nav>
  );
}
