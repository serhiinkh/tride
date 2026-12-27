import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { highlightQuote, markQuote } from "@/lib/citations";
import { fileExtension, isPlainTextFile, separateBlocks } from "@/lib/filePreview";
import { cn } from "@/lib/utils";

/** Text of a document that anyone may have written. It never runs, loads or embeds
 *  anything: HTML stays text, and images are only named. */
export function DocumentText({
  filename,
  content,
  quote,
  size = "sm",
}: {
  filename: string;
  content: string;
  quote?: string | null;
  /** "base" matches the text of a chat answer. */
  size?: "sm" | "base";
}) {
  if (isPlainTextFile(filename)) {
    const start = quote ? content.indexOf(quote) : -1;
    return (
      <p className={cn("whitespace-pre-wrap leading-7 [overflow-wrap:anywhere]", size === "base" ? "text-base" : "text-sm")}>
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
  // Everything but Markdown is text Tride extracted, with one line per block.
  const isMarkdown = [".md", ".markdown"].includes(fileExtension(filename));
  const marked = markQuote(content, quote);
  return (
    <div className={cn(size === "base" ? "prose-base" : "prose-sm", "prose max-w-none text-foreground [overflow-wrap:anywhere] prose-headings:mb-2 prose-headings:mt-5 prose-headings:text-base prose-headings:font-semibold prose-headings:text-foreground prose-p:my-3 prose-p:leading-7 prose-a:text-primary prose-blockquote:text-muted-foreground prose-strong:text-foreground prose-code:text-foreground prose-code:before:hidden prose-code:after:hidden prose-pre:overflow-x-auto prose-pre:bg-muted prose-pre:text-foreground prose-ul:my-3 prose-ol:my-3 prose-li:my-1 prose-th:text-foreground [&>:first-child]:mt-0 [&>:last-child]:mb-0")}>
      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[highlightQuote]} components={COMPONENTS}>
        {isMarkdown ? marked : separateBlocks(marked)}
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
  // Never load images from a document, and keep the app's address out of anything a
  // link opens.
  img: ({ alt }) => (alt ? <span>[image: {alt}]</span> : null),
  a: ({ children, href }) => (
    <a href={href} target="_blank" rel="noopener noreferrer nofollow" referrerPolicy="no-referrer">
      {children}
    </a>
  ),
};
