import { Plus } from "lucide-react";
import { useState } from "react";

import { CreateProjectDialog } from "@/components/CreateProjectDialog";
import { ProjectSwitcher } from "@/components/AppSidebar/ProjectSwitcher";
import { SidebarChats } from "@/components/AppSidebar/SidebarChats";
import { UserMenu } from "@/components/AppSidebar/UserMenu";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";

/**
 * Global left sidebar: brand + new project, project switcher, chats list
 * (when in a project context), user menu pinned at the bottom. Replaces the
 * old top header.
 */
export function AppSidebar() {
  const [createOpen, setCreateOpen] = useState(false);

  return (
    <aside className="flex h-screen w-64 flex-shrink-0 flex-col border-r border-border bg-muted/10">
      <div className="flex items-center justify-between p-3">
        <span className="text-base font-semibold tracking-tight">Tride</span>
        <Button
          variant="ghost"
          size="icon"
          className="h-7 w-7"
          onClick={() => setCreateOpen(true)}
          title="New project"
          aria-label="New project"
        >
          <Plus className="h-4 w-4" />
        </Button>
      </div>

      <Separator />
      <ProjectSwitcher />
      <SidebarChats />

      {/* Spacer so UserMenu pins to the bottom even when SidebarChats is empty. */}
      <div className="flex-1" />

      <Separator />
      <UserMenu />

      <CreateProjectDialog open={createOpen} onOpenChange={setCreateOpen} />
    </aside>
  );
}
