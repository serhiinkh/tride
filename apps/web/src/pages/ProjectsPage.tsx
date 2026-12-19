import { FolderPlus, Plus } from "lucide-react";
import { useState } from "react";

import { CreateProjectDialog } from "@/components/CreateProjectDialog";
import { PageContainer } from "@/components/PageContainer";
import { ProjectCard } from "@/components/ProjectCard";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useProjects } from "@/hooks/useProjects";

export function ProjectsPage() {
  const [createOpen, setCreateOpen] = useState(false);
  const { data: projects, isLoading, isError, error } = useProjects();
  const isEmpty = !isLoading && !isError && !projects?.length;

  return (
    <PageContainer>
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Projects</h1>
          <p className="text-sm text-muted-foreground">
            Each project is a workspace for sources you can ask questions about.
          </p>
        </div>
        {!isEmpty && (
          <Button onClick={() => setCreateOpen(true)}>
            <Plus data-icon="inline-start" />
            New project
          </Button>
        )}
      </div>

      {isLoading ? (
        <ProjectsSkeleton />
      ) : isError ? (
        <Card className="p-6">
          <p className="text-sm text-destructive">
            Failed to load projects: {error?.message ?? "unknown error"}
          </p>
        </Card>
      ) : !projects || projects.length === 0 ? (
        <EmptyState onCreate={() => setCreateOpen(true)} />
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {projects.map((project) => (
            <ProjectCard key={project.id} project={project} />
          ))}
        </div>
      )}

      <CreateProjectDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
    </PageContainer>
  );
}

function EmptyState({ onCreate }: { onCreate: () => void }) {
  return (
    <Card className="flex flex-col items-center justify-center gap-3 p-12 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary">
        <FolderPlus className="h-6 w-6" />
      </div>
      <div>
        <h2 className="text-base font-semibold">No projects yet</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Create your first project to start uploading sources.
        </p>
      </div>
      <Button onClick={onCreate} className="mt-2">
        <Plus className="mr-1.5 h-4 w-4" />
        New project
      </Button>
    </Card>
  );
}

function ProjectsSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
      {[0, 1, 2].map((i) => (
        <Card key={i} className="h-36 animate-pulse bg-muted/30" />
      ))}
    </div>
  );
}
