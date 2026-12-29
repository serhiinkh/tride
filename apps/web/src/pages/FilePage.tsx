import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { PageContainer } from "@/components/PageContainer";
import { SimpleTextFileEditor } from "@/components/SimpleTextFileEditor";
import { FileColumns } from "@/components/files/FileColumns";
import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import { FileMoreMenu } from "@/components/files/FileMoreMenu";
import { FilePreview } from "@/components/files/FilePreview";
import { PublicBadge } from "@/components/files/FileBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { useFile } from "@/hooks/useFiles";
import type { ProjectFile } from "@/lib/api";
import { googleDriveUrl, isEditableDirectUpload } from "@/lib/fileEditing";

/** One file at its own address. Text files open in the editor. */
export function FilePage() {
  const { projectId, fileId } = useParams<{ projectId: string; fileId: string }>();
  const file = useFile(projectId, fileId);
  const navigate = useNavigate();
  const location = useLocation();

  if (file.isLoading || !projectId) {
    return (
      <PageContainer>
        <Card className="h-64 animate-pulse bg-muted/20" />
      </PageContainer>
    );
  }

  if (!file.data) {
    const missing = file.error?.status === 404 || file.error?.status === 422;
    return (
      <PageContainer>
        <Empty className="border py-12">
          <EmptyHeader>
            <EmptyTitle>{missing ? "File not found" : "Could not load this file"}</EmptyTitle>
            <EmptyDescription>
              {missing
                ? "It may have been deleted, or the link is wrong."
                : "Check your connection and try again."}
            </EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            {missing ? (
              <Button asChild variant="outline">
                <Link to={`/projects/${projectId}/files`}>Go to Context</Link>
              </Button>
            ) : (
              <Button variant="outline" onClick={() => void file.refetch()}>
                Try again
              </Button>
            )}
          </EmptyContent>
        </Empty>
      </PageContainer>
    );
  }

  const { folder_id: folderId } = file.data;
  const back = () => {
    // "default" means this page was opened directly, so there is nothing behind it.
    if (location.key !== "default") void navigate(-1);
    else void navigate(`/projects/${projectId}/files${folderId ? `/f/${folderId}` : ""}`);
  };

  return (
    <PageContainer>
      {isEditableDirectUpload(file.data) ? (
        <SimpleTextFileEditor
          key={file.data.id}
          projectId={projectId}
          file={file.data}
          onBack={back}
        />
      ) : (
        <FileDetails
          key={file.data.id}
          projectId={projectId}
          file={file.data}
          onBack={back}
        />
      )}
    </PageContainer>
  );
}

/** For files Tride cannot edit, such as PDFs and Drive documents. */
function FileDetails({
  projectId,
  file,
  onBack,
}: {
  projectId: string;
  file: ProjectFile;
  onBack: () => void;
}) {
  const [historyOpen, setHistoryOpen] = useState(false);
  const driveUrl = file.source_provider === "google_drive" ? googleDriveUrl(file.external_id) : null;

  return (
    <section className="flex flex-col gap-3">
      <div className="flex min-h-9 flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <Button
            variant="ghost"
            size="icon"
            className="size-8 shrink-0 text-muted-foreground"
            aria-label="Back"
            title="Back"
            onClick={onBack}
          >
            <ArrowLeft className="size-4" />
          </Button>
          <h1 className="truncate text-lg font-semibold tracking-tight">{file.filename}</h1>
          <Badge variant="secondary" className="shrink-0">
            Read only
          </Badge>
          {file.is_public && <PublicBadge />}
        </div>
        <div className="flex items-center gap-2">
          {driveUrl && (
            <Button asChild variant="outline" size="sm" className="h-8">
              <a href={driveUrl} target="_blank" rel="noreferrer">
                Open in Drive
              </a>
            </Button>
          )}
          <Button asChild variant="outline" size="sm" className="h-8">
            <a href={`/v1/projects/${projectId}/files/${file.id}/download`}>Download</a>
          </Button>
          <Button variant="outline" size="sm" className="h-8" onClick={() => setHistoryOpen(true)}>
            History
          </Button>
          {file.source_type === "direct_upload" && !file.archived_at && (
            <FileMoreMenu projectId={projectId} file={file} />
          )}
        </div>
      </div>
      <FileColumns projectId={projectId} file={file}>
        <FilePreview key={file.sha256} file={file} />
      </FileColumns>
      {historyOpen && (
        <FileHistoryDialog
          projectId={projectId}
          fileId={file.id}
          filename={file.filename}
          onClose={() => setHistoryOpen(false)}
        />
      )}
    </section>
  );
}
