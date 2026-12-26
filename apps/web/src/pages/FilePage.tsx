import { ArrowLeft } from "lucide-react";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";

import { PageContainer } from "@/components/PageContainer";
import { SimpleTextFileEditor } from "@/components/SimpleTextFileEditor";
import { FileHistoryDialog } from "@/components/files/FileHistoryDialog";
import { FileNotes } from "@/components/files/FileNotes";
import { FileProcessingFeedback } from "@/components/files/FileProcessingFeedback";
import { FileSuggestionsLink } from "@/components/files/FileSuggestionsLink";
import { ReplaceFileButton } from "@/components/files/ReplaceFileButton";
import { FileTags } from "@/components/files/FileTags";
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
import { isEditableDirectUpload } from "@/lib/fileEditing";
import { fileTags } from "@/lib/fileTags";
import { formatBytes, formatRelative } from "@/lib/utils";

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

/** For files Tride cannot show or edit, such as PDFs and Drive documents. */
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
  const summary = file.attachments[0]?.summary;
  const folder = file.folder_display_path;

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
        </div>
        <div className="flex items-center gap-2">
          <FileSuggestionsLink projectId={projectId} fileId={file.id} className="mr-2" />
          <Button asChild variant="outline" size="sm" className="h-8">
            <a href={`/v1/projects/${projectId}/files/${file.id}/download`}>Download</a>
          </Button>
          {file.source_type === "direct_upload" && !file.archived_at && (
            <ReplaceFileButton projectId={projectId} file={file} />
          )}
          <Button
            variant="outline"
            size="sm"
            className="h-8"
            onClick={() => setHistoryOpen(true)}
          >
            History
          </Button>
        </div>
      </div>
      <FileNotes projectId={projectId} fileId={file.id} />
      <Card className="@container/file-row flex flex-col gap-3 p-4 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-muted-foreground">
            {formatBytes(file.byte_size)} · Added {formatRelative(file.created_at)}
            {folder && folder !== "/" && ` · ${folder.replace(/^\/|\/$/g, "")}`}
            {file.archived_at && " · Archived"}
          </p>
          <FileProcessingFeedback projectId={projectId} file={file} canRetry />
        </div>
        <FileTags tags={fileTags(file)} />
        {summary && <p className="max-w-prose leading-relaxed">{summary}</p>}
        <p className="text-muted-foreground">
          Tride cannot show this file type here. Download it to read it.
        </p>
      </Card>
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
