import { Check, ChevronsUpDown, FolderKanban } from "lucide-react";
import { useNavigate, useParams } from "react-router-dom";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useProject, useProjects } from "@/hooks/useProjects";
import { cn } from "@/lib/utils";

/**
 * Sidebar dropdown to switch between projects. Outside a project route the
 * trigger reads "Select a project"; inside one it shows the current project's
 * name plus a check next to it in the list.
 */
export function ProjectSwitcher() {
  const navigate = useNavigate();
  const { projectId } = useParams<{ projectId: string }>();
  const projects = useProjects();
  const current = useProject(projectId);

  const label = projectId
    ? current.data?.name ?? (current.isLoading ? "Loading…" : "Project")
    : "Select a project";

  return (
    <div className="px-3 pb-2 pt-3">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="outline"
            className="w-full justify-between font-normal"
          >
            <span className="flex min-w-0 items-center gap-2">
              <FolderKanban className="h-3.5 w-3.5 flex-shrink-0 text-muted-foreground" />
              <span className="truncate">{label}</span>
            </span>
            <ChevronsUpDown className="h-3.5 w-3.5 flex-shrink-0 text-muted-foreground" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="w-60">
          <div className="px-2 py-1.5 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
            Projects
          </div>
          {projects.isLoading ? (
            <DropdownMenuItem disabled>Loading…</DropdownMenuItem>
          ) : projects.isError ? (
            <DropdownMenuItem disabled className="text-destructive">
              Failed to load
            </DropdownMenuItem>
          ) : !projects.data || projects.data.length === 0 ? (
            <DropdownMenuItem disabled>No projects yet</DropdownMenuItem>
          ) : (
            projects.data.map((p) => (
              <DropdownMenuItem
                key={p.id}
                onSelect={() => navigate(`/projects/${p.slug}`)}
                className="gap-2"
              >
                <Check
                  className={cn(
                    "h-3.5 w-3.5 flex-shrink-0",
                    p.id === projectId || p.slug === projectId
                      ? "opacity-100"
                      : "opacity-0",
                  )}
                />
                <span className="truncate">{p.name}</span>
              </DropdownMenuItem>
            ))
          )}
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => navigate("/projects")}>
            All projects…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
