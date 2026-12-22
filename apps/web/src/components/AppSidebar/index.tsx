import { PanelLeftClose } from "lucide-react";

import { CollapsedSidebar } from "@/components/AppSidebar/CollapsedSidebar";
import { ProjectSwitcher } from "@/components/AppSidebar/ProjectSwitcher";
import { SidebarProjectNav } from "@/components/AppSidebar/SidebarProjectNav";
import { SidebarChats } from "@/components/AppSidebar/SidebarChats";
import { TrideMenu } from "@/components/AppSidebar/TrideMenu";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";

type Props = {
  open: boolean;
  onToggle: () => void;
};

/**
 * Global left sidebar. When `open`, renders a full column with brand + project
 * switcher + project nav + user menu. When closed, collapses to an icon rail
 * with the same destinations.
 */
export function AppSidebar({ open, onToggle }: Props) {
  if (!open) return <CollapsedSidebar onExpand={onToggle} />;

  return (
    <aside
      className={cn(
        "flex h-screen w-64 shrink-0 flex-col border-r border-border bg-muted/10",
      )}
    >
      <div className="flex items-center gap-1 p-3">
        <div className="min-w-0 flex-1"><ProjectSwitcher /></div>
        <Button variant="ghost" size="icon" className="size-7 shrink-0" onClick={onToggle} title="Hide sidebar" aria-label="Hide sidebar">
          <PanelLeftClose className="size-4" />
        </Button>
      </div>
      <Separator />
      <SidebarProjectNav />

      <div className="flex min-h-0 flex-1 flex-col"><SidebarChats /></div>

      <Separator />
      <TrideMenu />

    </aside>
  );
}
