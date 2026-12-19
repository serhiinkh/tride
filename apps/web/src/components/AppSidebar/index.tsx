import { PanelLeftClose, PanelLeftOpen, Plus } from "lucide-react";
import { useState } from "react";
import { useMatch } from "react-router-dom";

import { CreateProjectDialog } from "@/components/CreateProjectDialog";
import { ProjectSwitcher } from "@/components/AppSidebar/ProjectSwitcher";
import { SidebarProjectNav } from "@/components/AppSidebar/SidebarProjectNav";
import { SidebarChats } from "@/components/AppSidebar/SidebarChats";
import { UserMenu } from "@/components/AppSidebar/UserMenu";
import { TrideLogo } from "@/components/TrideLogo";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { cn } from "@/lib/utils";

type Props = {
  open: boolean;
  onToggle: () => void;
};

/**
 * Global left sidebar. When `open`, renders a full column with brand + project
 * switcher + project nav + user menu. When closed, collapses to a thin strip
 * with just the expand toggle so users can bring it back without leaving the
 * page.
 */
export function AppSidebar({ open, onToggle }: Props) {
  const [createOpen, setCreateOpen] = useState(false);
  const isProjectsPage = useMatch("/projects") !== null;

  if (!open) {
    return (
      <aside className="flex h-screen w-12 shrink-0 flex-col border-r border-border bg-muted/10">
        <Button
          variant="ghost"
          size="icon"
          className="m-2 size-8"
          onClick={onToggle}
          aria-label="Show sidebar"
          title="Show sidebar"
        >
          <PanelLeftOpen className="size-4" />
        </Button>
      </aside>
    );
  }

  return (
    <aside
      className={cn(
        "flex h-screen w-64 shrink-0 flex-col border-r border-border bg-muted/10",
      )}
    >
      <div className="flex items-center justify-between p-3">
        <div className="flex items-center gap-2">
          <TrideLogo />
          <span className="text-base font-semibold tracking-tight">Tride</span>
        </div>
        <div className="flex items-center gap-0.5">
          {!isProjectsPage && (
            <Button
              variant="ghost"
              size="icon"
              className="size-7"
              onClick={() => setCreateOpen(true)}
              title="New project"
              aria-label="New project"
            >
              <Plus className="size-4" />
            </Button>
          )}
          <Button
            variant="ghost"
            size="icon"
            className="size-7"
            onClick={onToggle}
            title="Hide sidebar"
            aria-label="Hide sidebar"
          >
            <PanelLeftClose className="size-4" />
          </Button>
        </div>
      </div>

      <Separator />
      <ProjectSwitcher />
      <SidebarProjectNav />

      <SidebarChats />

      <Separator />
      <UserMenu />

      <CreateProjectDialog open={createOpen} onOpenChange={setCreateOpen} />
    </aside>
  );
}
