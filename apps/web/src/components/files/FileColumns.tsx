import { Fragment, type ReactNode } from "react";

import { AssistantMarkdown } from "@/components/chat/AssistantMarkdown";
import { FileNotes } from "@/components/files/FileNotes";
import { FileProcessingFeedback } from "@/components/files/FileProcessingFeedback";
import { FileSuggestions } from "@/components/files/FileSuggestions";
import { FileTags } from "@/components/files/FileTags";
import { Card } from "@/components/ui/card";
import type { ProjectFile } from "@/lib/api";
import { documentKindLabel } from "@/lib/filePreview";
import { processingAttachment } from "@/lib/fileProcessing";
import { formatBytes, formatRelative } from "@/lib/utils";

/** The document with its details, suggestions and notes beside it, or above it on a
 *  small screen. */
export function FileColumns({
  projectId,
  file,
  children,
}: {
  projectId: string;
  file: ProjectFile;
  children: ReactNode;
}) {
  return (
    <div className="grid items-start gap-3 lg:grid-cols-[minmax(0,1fr)_20rem]">
      {/* First in the page, so that notes come before the document on a phone. */}
      <aside className="flex min-w-0 flex-col gap-3 lg:order-last">
        <FileAbout projectId={projectId} file={file} />
        <FileSuggestions projectId={projectId} fileId={file.id} />
        <FileNotes projectId={projectId} fileId={file.id} />
      </aside>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function FileAbout({ projectId, file }: { projectId: string; file: ProjectFile }) {
  const attachment = processingAttachment(file.attachments);
  const kind = documentKindLabel(file.document_kind);
  const folder = file.folder_display_path?.replace(/^\/|\/$/g, "");
  const facts: [string, string | null][] = [
    ["Type", kind],
    ["Size", formatBytes(file.byte_size)],
    ["Added", formatRelative(file.created_at)],
    ["Folder", folder || null],
    ["State", file.archived_at ? "Archived" : null],
  ];

  return (
    <Card className="flex flex-col gap-4 p-4 text-sm">
      {attachment && attachment.status !== "completed" && (
        <FileProcessingFeedback projectId={projectId} file={file} canRetry />
      )}
      {attachment?.summary && (
        <div>
          <h2 className="font-semibold">Summary</h2>
          <div className="mt-1">
            <AssistantMarkdown content={attachment.summary} citations={[]} variant="summary" />
          </div>
        </div>
      )}
      <dl className="grid grid-cols-[4rem_minmax(0,1fr)] gap-x-3 gap-y-1.5">
        {facts.map(
          ([name, value]) =>
            value && (
              <Fragment key={name}>
                <dt className="text-muted-foreground">{name}</dt>
                <dd className="break-words">{value}</dd>
              </Fragment>
            ),
        )}
      </dl>
      <FileTags tags={file.tags ?? []} showAll />
    </Card>
  );
}
