import { Avatar } from "@/components/Avatar";
import { Check, ChevronsUpDown } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { RailTooltip } from "@/components/AppSidebar/RailTooltip";
import { CreateProjectDialog } from "@/components/CreateProjectDialog";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { useAuth, useLogout } from "@/hooks/useAuth";
import { useProject, useProjects } from "@/hooks/useProjects";

export function ProjectSwitcher({ collapsed = false }: { collapsed?: boolean }) {
  const navigate = useNavigate();
  const { projectId } = useParams<{ projectId: string }>();
  const projects = useProjects();
  const current = useProject(projectId);
  const { user } = useAuth();
  const logout = useLogout();
  const [createOpen, setCreateOpen] = useState(false);
  const label = projectId ? current.data?.name ?? "Project" : "Projects";

  return (
    <>
      <DropdownMenu>
        {collapsed ? (
          <RailTooltip label={label}>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" size="icon" className="size-8 shrink-0" aria-label={`Project and account menu: ${label}`}>
                <Avatar url={current.data?.avatar_url} name={label} className="size-7" />
              </Button>
            </DropdownMenuTrigger>
          </RailTooltip>
        ) : <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="h-10 w-full min-w-0 justify-start gap-2 px-2" aria-label={`Project and account menu: ${label}`}>
            <Avatar url={current.data?.avatar_url} name={label} className="size-7" />
            <span className="min-w-0 flex-1 truncate text-left">{label}</span>
            <ChevronsUpDown aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
          </Button>
        </DropdownMenuTrigger>}
        <DropdownMenuContent align="start" side={collapsed ? "right" : "bottom"} sideOffset={collapsed ? 12 : 4} className="max-h-[80vh] w-72 overflow-y-auto">
          <div className="px-2 py-1.5 text-xs text-muted-foreground">Projects</div>
          {projects.isLoading ? <DropdownMenuItem disabled>Loading projects…</DropdownMenuItem>
            : projects.isError ? <DropdownMenuItem disabled>Could not load projects</DropdownMenuItem>
            : projects.data?.length ? projects.data.map((project) => (
              <DropdownMenuItem key={project.id} onSelect={() => navigate(`/projects/${project.slug}`)}>
                <Avatar url={project.avatar_url} name={project.name} className="size-6" />
                <span className="min-w-0 flex-1 truncate">{project.name}</span>
                {(project.id === projectId || project.slug === projectId) && <Check aria-hidden="true" className="size-3.5 shrink-0" />}
              </DropdownMenuItem>
            )) : <DropdownMenuItem disabled>No projects yet</DropdownMenuItem>}
          <DropdownMenuItem onSelect={() => setCreateOpen(true)}>New project</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => navigate('/projects')}>All projects</DropdownMenuItem>
          {projectId && <>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={() => navigate(`/projects/${projectId}/settings/general`)}>Project settings</DropdownMenuItem>
          </>}
          <DropdownMenuSeparator />
          <div className="mx-1 my-1 flex items-center gap-2 rounded-md bg-muted/50 px-2 py-2">
            <Avatar url={user?.avatar_url} name={user?.name || user?.email || "Account"} className="rounded-full" /><div className="min-w-0">
            <p className="truncate text-sm font-medium">{user?.name?.trim() || 'Your account'}</p>
            <p className="truncate text-xs text-muted-foreground" title={user?.email}>{user?.email}</p></div>
          </div>
          <DropdownMenuItem onSelect={() => navigate('/preferences')}>Preferences</DropdownMenuItem>
          {user?.is_admin && <DropdownMenuItem onSelect={() => navigate('/admin/ai-activity')}>Administration</DropdownMenuItem>}
          <DropdownMenuItem disabled={logout.isPending} onSelect={() => logout.mutate()}>{logout.isPending ? 'Logging out…' : 'Log out'}</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <CreateProjectDialog open={createOpen} onOpenChange={setCreateOpen} />
    </>
  );
}
