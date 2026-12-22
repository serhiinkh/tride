import { PanelLeftOpen } from "lucide-react";
import { useParams } from "react-router-dom";

import { NewChatButton } from "@/components/AppSidebar/NewChatButton";
import { ProjectSwitcher } from "@/components/AppSidebar/ProjectSwitcher";
import { RailChats } from "@/components/AppSidebar/RailChats";
import { RailTooltip } from "@/components/AppSidebar/RailTooltip";
import { SidebarProjectNav } from "@/components/AppSidebar/SidebarProjectNav";
import { TrideMenu } from "@/components/AppSidebar/TrideMenu";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";

/** Icon rail with the same destinations as the full sidebar. */
export function CollapsedSidebar({ onExpand }: { onExpand: () => void }) {
  const { projectId } = useParams<{ projectId: string }>();

  return (
    <aside className="flex h-screen w-12 shrink-0 flex-col items-center gap-2 overflow-y-auto border-r border-border bg-muted/10 py-3 [scrollbar-width:none]">
      <RailTooltip label="Show sidebar">
        <Button variant="ghost" size="icon" className="size-8 shrink-0" onClick={onExpand} aria-label="Show sidebar">
          <PanelLeftOpen aria-hidden="true" className="size-4" />
        </Button>
      </RailTooltip>
      <ProjectSwitcher collapsed />
      {projectId && (
        <>
          <Separator className="w-6" />
          <SidebarProjectNav collapsed />
          <Separator className="w-6" />
          <NewChatButton key={projectId} projectId={projectId} collapsed />
          <RailChats projectId={projectId} />
        </>
      )}
      <div className="mt-auto shrink-0"><TrideMenu collapsed /></div>
    </aside>
  );
}
