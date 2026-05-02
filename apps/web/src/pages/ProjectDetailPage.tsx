import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useProject } from "@/hooks/useProjects";

export function ProjectDetailPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const { data: project, isLoading, isError, error } = useProject(projectId);

  return (
    <div className="space-y-6">
      <div>
        <Button variant="ghost" size="sm" asChild className="-ml-2 mb-2">
          <Link to="/projects">
            <ArrowLeft className="mr-1.5 h-4 w-4" />
            All projects
          </Link>
        </Button>

        {isLoading ? (
          <div className="h-8 w-64 animate-pulse rounded bg-muted/30" />
        ) : isError ? (
          <p className="text-sm text-destructive">
            {error?.status === 404 ? "Project not found." : (error?.message ?? "Failed to load")}
          </p>
        ) : project ? (
          <div className="flex items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{project.name}</h1>
            {project.your_role && (
              <Badge variant={project.your_role === "owner" ? "default" : "outline"}>
                {project.your_role}
              </Badge>
            )}
          </div>
        ) : null}

        {project?.description && (
          <p className="mt-1 text-sm text-muted-foreground">{project.description}</p>
        )}
      </div>

      <Card className="p-6">
        <p className="text-sm font-medium">Coming next</p>
        <p className="mt-2 text-xs text-muted-foreground">
          Files, members, and search are landing in the next iterations
          (UI-3, UI-4, UI-5).
        </p>
      </Card>
    </div>
  );
}
