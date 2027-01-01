import { Download, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";

import { DocumentText } from "@/components/DocumentText";
import { SideDrawer } from "@/components/SideDrawer";
import { Button } from "@/components/ui/button";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { type Citation, type CitationCheck } from "@/lib/api";
import { isAvailable, readableDates, sourcePath, textName, UNAVAILABLE_SOURCE } from "@/lib/citations";

type Props = {
  projectId: string;
  citation: Citation;
  /** 1-based number of the citation in the message, matching the badge that
   *  was clicked. Missing when opened from the list of actions. */
  index?: number;
  truncated?: boolean;
  /** The check of the claim whose badge was clicked. */
  check?: CitationCheck;
  onClose: () => void;
};

/**
 * Shows the cited passage: beside the chat on large screens, over it on smaller
 * ones. Renders straight from the citation saved with the answer, so it needs no
 * request and is always available.
 */
export function SourcePanel(props: Props) {
  const isOverlay = useMediaQuery("(max-width: 1023px)");
  if (!isOverlay) {
    return (
      <aside aria-label="Source" className="h-full w-96 shrink-0 border-l border-border">
        <SourceContent {...props} />
      </aside>
    );
  }
  return (
    <SideDrawer
      open
      onClose={props.onClose}
      side="right"
      title={`Source: ${props.citation.filename}`}
      description="The cited text from this source."
    >
      <SourceContent {...props} />
    </SideDrawer>
  );
}

function SourceContent({ projectId, citation, index, truncated = false, check, onClose }: Props) {
  const passage = useRef<HTMLDivElement>(null);
  const quote = check?.quote;
  useEffect(() => {
    if (quote) passage.current?.querySelector("mark")?.scrollIntoView({ block: "center" });
  }, [quote, citation.chunk_id]);

  // The session cookie authorizes this, and the API answers with the original file.
  const available = isAvailable(citation);
  const downloadHref = `/v1/projects/${projectId}/files/${citation.file_id}/download`;

  return (
    <div className="flex h-full flex-col">
      <header className="flex shrink-0 flex-col gap-2 border-b border-border p-4">
        <div className="flex items-center gap-1">
          <span className="flex-1 text-xs font-medium text-muted-foreground">
            {index != null ? `Source ${index}` : "Source"}
          </span>
          {available && !citation.ticket_id && (
            <Button variant="ghost" size="icon" className="size-8" asChild>
              <a href={downloadHref} download={citation.filename} aria-label="Download file" title="Download file">
                <Download aria-hidden="true" className="size-4" />
              </a>
            </Button>
          )}
          <Button variant="ghost" size="icon" className="size-8" onClick={onClose} aria-label="Close source" title="Close">
            <X aria-hidden="true" className="size-4" />
          </Button>
        </div>
        <h2 className="text-sm font-semibold leading-6 [overflow-wrap:anywhere]">
          {available ? (
            <Link
              to={sourcePath(projectId, citation)}
              title={citation.ticket_id ? "Open ticket" : "Open file"}
              className="underline-offset-4 hover:underline"
            >
              {citation.filename}
            </Link>
          ) : (
            citation.filename
          )}
        </h2>
        {citation.page_no != null && <p className="text-xs text-muted-foreground">Page {citation.page_no}</p>}
        {citation.dates && <p className="text-xs text-muted-foreground">{readableDates(citation.dates)}</p>}
      </header>
      <div ref={passage} className="scrollbar-thin min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
        {check?.supported === false && (
          <p className="mb-4 rounded-md border border-dashed border-amber-600 p-3 text-xs leading-5 text-foreground dark:border-amber-400">
            <strong className="font-medium">Not confirmed.</strong> An automatic check did not find this claim in the
            cited text. Compare them before you rely on it.
          </p>
        )}
        {available ? (
          <>
            <h3 className="mb-3 text-xs font-medium text-muted-foreground">
              {truncated ? "Cited text, shortened" : "Cited text"}
            </h3>
            <DocumentText filename={textName(citation)} content={citation.content} quote={quote} />
          </>
        ) : (
          <p className="text-sm text-muted-foreground">{UNAVAILABLE_SOURCE}</p>
        )}
      </div>
    </div>
  );
}
