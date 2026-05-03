import { ArrowLeft } from "lucide-react";
import { Link, NavLink, Outlet, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useProject } from "@/hooks/useProjects";
import { cn } from "@/lib/utils";

const TABS = [
  { to: "chat", label: "Chat" },
  { to: "files", label: "Files" },
  { to: "members", label: "Members" },
  { to: "settings", label: "Settings" },
] as const;

export function ProjectLayout() {
  const { projectId } = useParams<{ projectId: string }>();
  const project = useProject(projectId);

  return (
    <div className="space-y-6">
      <div>
        <Button variant="ghost" size="sm" asChild className="-ml-2 mb-2">
          <Link to="/projects">
            <ArrowLeft className="mr-1.5 h-4 w-4" />
            All projects
          </Link>
        </Button>

        {project.isLoading ? (
          <div className="h-8 w-64 animate-pulse rounded bg-muted/30" />
        ) : project.isError ? (
          <p className="text-sm text-destructive">
            {project.error?.status === 404
              ? "Project not found."
              : project.error?.message ?? "Failed to load project"}
          </p>
        ) : project.data ? (
          <>
            <div className="flex items-center gap-3">
              <h1 className="text-2xl font-semibold tracking-tight">
                {project.data.name}
              </h1>
              {project.data.your_role && (
                <Badge
                  variant={project.data.your_role === "owner" ? "default" : "outline"}
                >
                  {project.data.your_role}
                </Badge>
              )}
            </div>
            {project.data.description && (
              <p className="mt-1 text-sm text-muted-foreground">
                {project.data.description}
              </p>
            )}
          </>
        ) : null}
      </div>

      <div className="border-b border-border">
        <nav className="-mb-px flex gap-6">
          {TABS.map((tab) => (
            <NavLink
              key={tab.to}
              to={tab.to}
              className={({ isActive }) =>
                cn(
                  "border-b-2 px-1 pb-3 text-sm transition-colors",
                  isActive
                    ? "border-primary font-medium text-foreground"
                    : "border-transparent text-muted-foreground hover:text-foreground",
                )
              }
            >
              {tab.label}
            </NavLink>
          ))}
        </nav>
      </div>

      <Outlet />
    </div>
  );
}
