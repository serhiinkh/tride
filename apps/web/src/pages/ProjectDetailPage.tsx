import { ArrowLeft, FileText } from "lucide-react";
import { Link, useParams } from "react-router-dom";

import { FileRow } from "@/components/FileRow";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { UploadButton } from "@/components/UploadButton";
import { useFiles } from "@/hooks/useFiles";
import { useProject } from "@/hooks/useProjects";

export function ProjectDetailPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const project = useProject(projectId);
  const files = useFiles(projectId);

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
        ) : null}

        {project.data?.description && (
          <p className="mt-1 text-sm text-muted-foreground">
            {project.data.description}
          </p>
        )}
      </div>

      <FilesSection
        projectId={projectId!}
        canModify={project.data?.your_role !== null && project.data?.your_role !== undefined}
        loading={files.isLoading}
        error={files.error?.message ?? null}
        files={files.data}
      />
    </div>
  );
}

type FilesSectionProps = {
  projectId: string;
  canModify: boolean;
  loading: boolean;
  error: string | null;
  files: ReturnType<typeof useFiles>["data"];
};

function FilesSection({ projectId, canModify, loading, error, files }: FilesSectionProps) {
  return (
    <section className="space-y-3">
      <div className="flex items-end justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Files</h2>
          <p className="text-xs text-muted-foreground">
            Upload PDFs, docs, transcripts, or notes — Tride parses them and
            makes them searchable.
          </p>
        </div>
        {canModify && <UploadButton projectId={projectId} />}
      </div>

      {loading ? (
        <Card className="h-32 animate-pulse bg-muted/20" />
      ) : error ? (
        <Card className="p-6">
          <p className="text-sm text-destructive">Failed to load files: {error}</p>
        </Card>
      ) : !files || files.length === 0 ? (
        <EmptyFiles canUpload={canModify} projectId={projectId} />
      ) : (
        <Card className="overflow-hidden p-0">
          {files.map((file) => (
            <FileRow
              key={file.id}
              projectId={projectId}
              file={file}
              canDelete={canModify}
            />
          ))}
        </Card>
      )}
    </section>
  );
}

function EmptyFiles({ canUpload, projectId }: { canUpload: boolean; projectId: string }) {
  return (
    <Card className="flex flex-col items-center justify-center gap-3 p-12 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary">
        <FileText className="h-6 w-6" />
      </div>
      <div>
        <h3 className="text-base font-semibold">No files yet</h3>
        <p className="mt-1 text-sm text-muted-foreground">
          Upload a file to start grounding your questions in this project's data.
        </p>
      </div>
      {canUpload && (
        <div className="mt-2">
          <UploadButton projectId={projectId} />
        </div>
      )}
    </Card>
  );
}
