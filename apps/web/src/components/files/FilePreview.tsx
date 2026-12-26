import { useState } from "react";

import { DocumentText } from "@/components/DocumentText";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useExtractedText, useFileUrl } from "@/hooks/useFilePreview";
import type { ProjectFile } from "@/lib/api";
import { fileExtension, filePreview, separateBlocks } from "@/lib/filePreview";
import { processingAttachment } from "@/lib/fileProcessing";

const HEIGHT = "h-[70dvh] lg:h-[calc(100dvh-8rem)]";

/** The document itself where the browser can show it, otherwise its text. */
export function FilePreview({ file }: { file: ProjectFile }) {
  const preview = filePreview(file.filename);
  const [unreadable, setUnreadable] = useState(false);

  if (preview.kind === "pdf" && navigator.pdfViewerEnabled !== false) {
    return <PdfPreview file={file} mimeType={preview.mimeType} />;
  }
  if (preview.kind === "image" && !unreadable) {
    return (
      <ImagePreview file={file} mimeType={preview.mimeType} onUnreadable={() => setUnreadable(true)} />
    );
  }
  return <TextPreview file={file} />;
}

function PdfPreview({ file, mimeType }: { file: ProjectFile; mimeType: string }) {
  const { url, isError, refetch } = useFileUrl(file, mimeType);
  if (isError) return <LoadError onRetry={() => void refetch()} />;
  if (!url) return <Card className={`${HEIGHT} animate-pulse bg-muted/20`} />;
  // Without the page list and as wide as the frame, where the browser supports it.
  return (
    <Card className="overflow-hidden p-0">
      <iframe src={`${url}#navpanes=0&view=FitH`} title={file.filename} className={`${HEIGHT} block w-full`} />
    </Card>
  );
}

function ImagePreview({
  file,
  mimeType,
  onUnreadable,
}: {
  file: ProjectFile;
  mimeType: string;
  onUnreadable: () => void;
}) {
  const { url, isError, refetch } = useFileUrl(file, mimeType);
  if (isError) return <LoadError onRetry={() => void refetch()} />;
  if (!url) return <Card className="h-64 animate-pulse bg-muted/20" />;
  return (
    <Card className="flex justify-center bg-muted/20 p-4">
      <img
        src={url}
        alt={file.filename}
        className="max-h-[calc(100dvh-10rem)] max-w-full object-contain"
        onError={onUnreadable}
      />
    </Card>
  );
}

function TextPreview({ file }: { file: ProjectFile }) {
  const attachment = processingAttachment(file.attachments);
  if (attachment?.status !== "completed") {
    return (
      <Card className="p-4 text-sm text-muted-foreground">
        {attachment?.status === "failed"
          ? "Tride could not read this file. Download it to open it."
          : "Tride is reading this file. Its text will appear here."}
      </Card>
    );
  }
  return <ExtractedText file={file} version={`${attachment.id}:${attachment.completed_at}`} />;
}

function ExtractedText({ file, version }: { file: ProjectFile; version: string }) {
  const text = useExtractedText(file, version);
  if (text.isLoading) return <Card className="h-64 animate-pulse bg-muted/20" />;
  if (text.isError && !text.data) {
    return text.error.status === 409 ? (
      <Card className="p-4 text-sm text-muted-foreground">
        This file has no text that Tride can read. Download it to open it.
      </Card>
    ) : (
      <LoadError onRetry={() => void text.refetch()} />
    );
  }
  const content = text.data?.pages.map((page) => page.content).join("") ?? "";
  // Markdown files from Drive arrive as they were written.
  const isMarkdown = fileExtension(file.filename) === ".md";
  return (
    <Card className="min-w-0 p-0">
      <h2 className="border-b px-4 py-3 text-xs text-muted-foreground">
        Text Tride reads from this file. Download it to see the original layout.
      </h2>
      <div className="p-4 sm:p-6">
        <DocumentText filename={file.filename} content={isMarkdown ? content : separateBlocks(content)} />
        {text.hasNextPage && (
          <Button
            variant="outline"
            size="sm"
            className="mt-6"
            disabled={text.isFetchingNextPage}
            onClick={() => void text.fetchNextPage()}
          >
            {text.isFetchingNextPage ? "Loading…" : "Show more"}
          </Button>
        )}
      </div>
    </Card>
  );
}

function LoadError({ onRetry }: { onRetry: () => void }) {
  return (
    <Card className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm">
      Could not load this file.
      <Button variant="outline" size="sm" onClick={onRetry}>
        Try again
      </Button>
    </Card>
  );
}
