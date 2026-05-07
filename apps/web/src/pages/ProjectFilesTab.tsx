import { FileText } from "lucide-react";
import { useParams } from "react-router-dom";

import { FileRow } from "@/components/FileRow";
import { PageContainer } from "@/components/PageContainer";
import { Card } from "@/components/ui/card";
import { UploadButton } from "@/components/UploadButton";
import { useFiles } from "@/hooks/useFiles";
import { useProject } from "@/hooks/useProjects";

export function ProjectFilesTab() {
  const { projectId } = useParams<{ projectId: string }>();
  const project = useProject(projectId);
  const files = useFiles(projectId);

  // canModify: any member can upload/delete files; only non-members are blocked
  // (and they can't even reach this page — the membership dep on the API gates them).
  const canModify =
    project.data?.your_role !== null && project.data?.your_role !== undefined;

  return (
    <PageContainer>
    <section className="space-y-3">
      <div className="flex items-end justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Files</h2>
          <p className="text-xs text-muted-foreground">
            Upload PDFs, docs, transcripts, or notes — Tride parses them and
            makes them searchable.
          </p>
        </div>
        {canModify && projectId && <UploadButton projectId={projectId} />}
      </div>

      {files.isLoading ? (
        <Card className="h-32 animate-pulse bg-muted/20" />
      ) : files.isError ? (
        <Card className="p-6">
          <p className="text-sm text-destructive">
            Failed to load files: {files.error?.message}
          </p>
        </Card>
      ) : !files.data || files.data.length === 0 ? (
        <EmptyFiles canUpload={canModify} projectId={projectId!} />
      ) : (
        <Card className="overflow-hidden p-0">
          {files.data.map((file) => (
            <FileRow
              key={file.id}
              projectId={projectId!}
              file={file}
              canDelete={canModify}
            />
          ))}
        </Card>
      )}
    </section>
    </PageContainer>
  );
}

function EmptyFiles({
  canUpload,
  projectId,
}: {
  canUpload: boolean;
  projectId: string;
}) {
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
