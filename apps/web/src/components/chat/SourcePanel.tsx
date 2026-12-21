import { ArrowLeft, Download, FileText } from "lucide-react";

import { Button } from "@/components/ui/button";
import { type Citation } from "@/lib/api";

type Props = {
  projectId: string;
  citation: Citation;
  /** 1-based number of the citation in the message; shown next to the
   *  filename so it matches the [N]th pill the user clicked. */
  index?: number;
  truncated?: boolean;
  onClose: () => void;
};

/**
 * Right-column panel showing the cited chunk. Renders straight from the
 * citation snapshot embedded in the assistant message — no extra fetch
 * needed, the content was captured at write time so it's always available.
 */
export function SourcePanel({ projectId, citation, index, truncated = false, onClose }: Props) {
  // Browser hits this URL with the session cookie attached; the API streams
  // the original bytes back with `Content-Disposition: attachment`. The
  // `download` attr suggests the saved name even on cross-origin redirects.
  const downloadHref = `/v1/projects/${projectId}/files/${citation.file_id}/download`;

  return (
    <aside className="flex h-full w-96 shrink-0 flex-col border-l border-border">
      <header className="flex items-center gap-2 px-3 py-2">
        <Button
          variant="ghost"
          size="icon"
          className="size-8"
          onClick={onClose}
          aria-label="Close source panel"
          title="Close"
        >
          <ArrowLeft className="size-4" />
        </Button>
        {index != null && (
          <span className="rounded bg-primary/10 px-2 py-0.5 text-xs font-medium text-primary">
            [{index}]
          </span>
        )}
        <FileText className="size-4 shrink-0 text-muted-foreground" />
        <a
          href={downloadHref}
          download={citation.filename}
          title={`Download ${citation.filename}`}
          className="group inline-flex min-w-0 flex-1 items-center gap-1 text-sm font-medium text-foreground hover:text-primary"
        >
          <span className="truncate">{citation.filename}</span>
          <Download className="size-3.5 shrink-0 opacity-0 transition-opacity group-hover:opacity-100" />
        </a>
      </header>

      {citation.page_no != null && (
        <div className="px-3 pb-2 text-[11px] text-muted-foreground">
          Page {citation.page_no}
        </div>
      )}

      {truncated && <p className="px-3 pb-2 text-xs text-muted-foreground">Passage shortened</p>}
      <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-foreground">
          {citation.content}
        </pre>
      </div>
    </aside>
  );
}
