import { Download, X } from "lucide-react";
import { useEffect, useRef } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { SideDrawer } from "@/components/SideDrawer";
import { Button } from "@/components/ui/button";
import { useMediaQuery } from "@/hooks/useMediaQuery";
import { type Citation, type CitationCheck } from "@/lib/api";
import { highlightQuote, markQuote } from "@/lib/citations";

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
      description="The cited section of this file."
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
      <div ref={passage} className="scrollbar-thin min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
        {check?.supported === false && (
          <p className="mb-4 rounded-md border border-dashed border-amber-600 p-3 text-xs leading-5 text-foreground dark:border-amber-400">
            <strong className="font-medium">Not confirmed.</strong> An automatic check did not find this claim in the
            cited sections. Compare them before you rely on it.
          </p>
        )}
        <h3 className="mb-3 text-xs font-medium text-muted-foreground">
          {truncated ? "Cited section, shortened" : "Cited section"}
        </h3>
        <Passage filename={citation.filename} content={citation.content} quote={quote} />
      </div>
    </div>
  );
}

/** Plain text files keep their own line breaks. Everything else is parsed as Markdown. */
function Passage({ filename, content, quote }: { filename: string; content: string; quote?: string | null }) {
  if (filename.toLowerCase().endsWith(".txt")) {
    const start = quote ? content.indexOf(quote) : -1;
    return (
      <p className="whitespace-pre-wrap text-sm leading-7 [overflow-wrap:anywhere]">
        {quote && start >= 0 ? (
          <>
            {content.slice(0, start)}
            <mark className={MARK}>{quote}</mark>
            {content.slice(start + quote.length)}
          </>
        ) : (
          content
        )}
      </p>
    );
  }
  return (
    <div className="prose prose-sm max-w-none text-foreground [overflow-wrap:anywhere] prose-headings:mb-2 prose-headings:mt-5 prose-headings:text-base prose-headings:font-semibold prose-headings:text-foreground prose-p:my-3 prose-p:leading-7 prose-a:text-primary prose-blockquote:text-muted-foreground prose-strong:text-foreground prose-code:text-foreground prose-code:before:hidden prose-code:after:hidden prose-pre:overflow-x-auto prose-pre:bg-muted prose-pre:text-foreground prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-th:text-foreground [&>:first-child]:mt-0 [&>:last-child]:mb-0">
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[highlightQuote]} components={COMPONENTS}>
        {markQuote(content, quote)}
      </ReactMarkdown>
    </div>
  );
}

const MARK = "rounded-sm bg-amber-200/70 px-0.5 text-inherit dark:bg-amber-400/25";

const COMPONENTS: Components = {
  mark: ({ children }) => <mark className={MARK}>{children}</mark>,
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
