import { Download, X } from "lucide-react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { SideDrawer } from "@/components/SideDrawer";
import { Button } from "@/components/ui/button";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { type Citation } from "@/lib/api";

type Props = {
  projectId: string;
  citation: Citation;
  /** 1-based number of the citation in the message, matching the badge that
   *  was clicked. Missing when opened from the list of actions. */
  index?: number;
  truncated?: boolean;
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
      description="The cited passage from this file."
    >
      <SourceContent {...props} />
    </SideDrawer>
  );
}

function SourceContent({ projectId, citation, index, truncated = false, onClose }: Props) {
  // The session cookie authorizes this, and the API answers with the original file.
  const downloadHref = `/v1/projects/${projectId}/files/${citation.file_id}/download`;

  return (
    <div className="flex h-full flex-col">
      <header className="flex shrink-0 flex-col gap-2 border-b border-border p-4">
        <div className="flex items-center gap-1">
          <span className="flex-1 text-xs font-medium text-muted-foreground">
            {index != null ? `Source ${index}` : "Source"}
          </span>
          <Button variant="ghost" size="icon" className="size-8" asChild>
            <a href={downloadHref} download={citation.filename} aria-label="Download file" title="Download file">
              <Download aria-hidden="true" className="size-4" />
            </a>
          </Button>
          <Button variant="ghost" size="icon" className="size-8" onClick={onClose} aria-label="Close source" title="Close">
            <X aria-hidden="true" className="size-4" />
          </Button>
        </div>
        <h2 className="text-sm font-semibold leading-6 [overflow-wrap:anywhere]">{citation.filename}</h2>
        {citation.page_no != null && <p className="text-xs text-muted-foreground">Page {citation.page_no}</p>}
      </header>
      <div className="scrollbar-thin min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
        <h3 className="mb-3 text-xs font-medium text-muted-foreground">
          {truncated ? "Cited passage, shortened" : "Cited passage"}
        </h3>
        <Passage filename={citation.filename} content={citation.content} />
      </div>
    </div>
  );
}

/** Plain text files keep their own line breaks. Everything else is parsed as Markdown. */
function Passage({ filename, content }: { filename: string; content: string }) {
  if (filename.toLowerCase().endsWith(".txt")) {
    return <p className="whitespace-pre-wrap text-sm leading-7 [overflow-wrap:anywhere]">{content}</p>;
  }
  return (
    <div className="prose prose-sm max-w-none text-foreground [overflow-wrap:anywhere] prose-headings:mb-2 prose-headings:mt-5 prose-headings:text-base prose-headings:font-semibold prose-headings:text-foreground prose-p:my-3 prose-p:leading-7 prose-a:text-primary prose-blockquote:text-muted-foreground prose-strong:text-foreground prose-code:text-foreground prose-code:before:hidden prose-code:after:hidden prose-pre:overflow-x-auto prose-pre:bg-muted prose-pre:text-foreground prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-th:text-foreground [&>:first-child]:mt-0 [&>:last-child]:mb-0">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={COMPONENTS}>{content}</ReactMarkdown>
    </div>
  );
}

const COMPONENTS: Components = {
  table: ({ children }) => (
    <div className="my-3 overflow-x-auto rounded-md border border-border [overflow-wrap:normal]">
      <table className="!my-0 min-w-full text-xs [&_td]:px-3 [&_td]:py-2 [&_th]:bg-muted [&_th]:px-3 [&_th]:py-2 [&_th]:!text-xs">
        {children}
      </table>
    </div>
  ),
  // Passages are document text: never load images from them, and keep the chat URL
  // out of anything a link opens.
  img: ({ alt }) => (alt ? <span>[image: {alt}]</span> : null),
  a: ({ children, href }) => (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow" referrerPolicy="no-referrer">
      {children}
    </a>
  ),
};
