import type { Citation } from "@/lib/api";

/** Keep distinct passages from the same file and retain their original [N] IDs. */
export function uniqueCitationRefs(
  refs: readonly number[],
  citations: readonly { chunk_id: string }[],
): number[] {
  const seen = new Set<string>();
  return refs.filter((n) => {
    if (!Number.isInteger(n) || n < 1 || n > citations.length) return false;
    const id = citations[n - 1].chunk_id;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

/** One `[N]` cluster: the markers that belong to the same claim. */
export type CitationCluster = { refs: number[]; text: string; marker?: number };

// One bracket, then more brackets separated only by spaces or commas. The
// separators after the last bracket are not part of the cluster, so the
// space or punctuation that follows a citation stays in the text.
const CLUSTER = String.raw`\[[\d,\s]*\d[\d,\s]*\](?:[\s,]*\[[\d,\s]*\d[\d,\s]*\])*`;
// A cluster's number, written in invisible characters so it survives Markdown parsing.
const TAG = "\u2063";
const ZERO = "\u2061";
const ONE = "\u2062";
const CLUSTER_RE = new RegExp(`(${CLUSTER})(?:${TAG}([${ZERO}${ONE}]+)${TAG})?`, "g");
const CODE_OR_CLUSTER_RE = new RegExp(`\`\`\`[\\s\\S]*?(?:\`\`\`|$)|\`[^\`\\n]*\`|(${CLUSTER})`, "g");

/** Number the clusters of an answer, so each badge finds the check of its own claim.
 *  Counts like `find_claims` in the API's citation_check.py: in order, skipping code. */
export function numberedClusters(content: string): string {
  let next = 0;
  return content.replace(CODE_OR_CLUSTER_RE, (match, cluster: string | undefined, offset: number) => {
    if (cluster === undefined) return match;
    const digits = (next++).toString(2).replaceAll("0", ZERO).replaceAll("1", ONE);
    // `[1](…)` is a link. Anything in between would break it.
    return content[offset + match.length] === "(" ? match : `${match}${TAG}${digits}${TAG}`;
  });
}

type Checked = { checks?: readonly { marker: number; supported: boolean; quote: string | null }[] | null };

/** The check of the claim a badge belongs to, if there is one. */
export function checkFor(citation: Checked, marker: number | undefined) {
  return marker === undefined ? undefined : citation.checks?.find((check) => check.marker === marker);
}

// Unusual brackets around a quote. Markdown treats them as punctuation, so bold text
// next to them still works.
const QUOTE_START = "\u2983";
const QUOTE_END = "\u2984";

/** Mark `quote` inside a Markdown passage for `highlightQuote`. */
export function markQuote(content: string, quote: string | null | undefined): string {
  const start = quote ? content.indexOf(quote) : -1;
  if (!quote || start < 0 || content.includes(QUOTE_START) || content.includes(QUOTE_END)) return content;
  const end = start + quote.length;
  return content.slice(0, start) + QUOTE_START + quote + QUOTE_END + content.slice(end);
}

type HastNode = {
  type: string;
  tagName?: string;
  value?: string;
  properties?: Record<string, unknown>;
  children?: HastNode[];
};

/** Rehype plugin: put the marked quote in `<mark>`, also across bold text, links and cells. */
export function highlightQuote() {
  return (tree: HastNode) => {
    let inside = false;
    const visit = (node: HastNode): HastNode[] => {
      if (node.type === "text") {
        const out: HastNode[] = [];
        for (const part of (node.value ?? "").split(/([\u2983\u2984])/)) {
          if (part === QUOTE_START) inside = true;
          else if (part === QUOTE_END) inside = false;
          else if (part) {
            const text = { type: "text", value: part };
            out.push(
              inside && part.trim()
                ? { type: "element", tagName: "mark", properties: {}, children: [text] }
                : text,
            );
          }
        }
        return out;
      }
      // A bare web address at the end of the quote takes the bracket into its link.
      if (typeof node.properties?.href === "string") {
        node.properties.href = node.properties.href.replace(/%E2%A6%8[34]|[\u2983\u2984]/gi, "");
      }
      if (node.children) node.children = node.children.flatMap(visit);
      return [node];
    };
    visit(tree);
  };
}

/** Split text into plain strings and citation clusters, in order. */
export function splitCitationText(text: string): Array<string | CitationCluster> {
  const out: Array<string | CitationCluster> = [];
  let last = 0;
  for (const match of text.matchAll(CLUSTER_RE)) {
    const start = match.index ?? 0;
    if (start > last) out.push(text.slice(last, start));
    const refs = [...match[1].matchAll(/\[([\d,\s]+)\]/g)].flatMap((m) =>
      m[1]
        .split(",")
        .map((token) => parseInt(token.trim(), 10))
        .filter((n) => Number.isFinite(n) && n > 0),
    );
    const tag = match[2]?.replaceAll(ZERO, "0").replaceAll(ONE, "1");
    out.push({ refs, text: match[1], ...(tag ? { marker: parseInt(tag, 2) } : {}) });
    last = start + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

/** Whether inline code holds nothing but markers of existing sources. Models sometimes
 *  write `[1][3]` in backticks and still mean citations. */
export function isCitationCode(text: string, sourceCount: number): boolean {
  const parts = splitCitationText(text.trim());
  const [cluster] = parts;
  return (
    parts.length === 1 &&
    typeof cluster === "object" &&
    cluster.refs.length > 0 &&
    cluster.refs.every((n) => n <= sourceCount)
  );
}

const CITED_RE = new RegExp(`[ \\t]*(\`\`\`[\\s\\S]*?(?:\`\`\`|$)|\`[^\`\\n]*\`|${CLUSTER})`, "g");

/** An answer without its source numbers, for use outside the chat, where they mean nothing. */
export function withoutCitations(content: string, sourceCount: number): string {
  return content.replace(CITED_RE, (match, part: string, offset: number) => {
    // `[1](…)` is a link. A number without a source, and code such as `items[1]`, is text.
    const isLink = content[offset + match.length] === "(";
    const marker = part.startsWith("`") ? part.slice(1, -1) : part;
    return !isLink && isCitationCode(marker, sourceCount) ? "" : match;
  });
}

/** Markdown as plain lines, for small previews that cannot show tables or headings. */
export function plainExcerpt(text: string): string {
  return text
    .split("\n")
    .filter((line) => line.trim() && !/^[\s|:-]+$/.test(line))
    .map((line) =>
      line.trim().startsWith("|")
        ? line.trim().replace(/^\||\|$/g, "").split("|").map((cell) => cell.trim()).filter(Boolean).join(" · ")
        : line.replace(/^#{1,6}\s+/, ""),
    )
    .join("\n")
    .replace(/\*\*(.+?)\*\*/g, "$1");
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** The dates of a file for people: "Dated December 2026, valid from 1 February 2027". */
export function readableDates(dates: string): string {
  const text = dates.replace(/(\d{4})-(\d{2})(?:-(\d{2}))?/g, (match, year, month, day) => {
    const name = MONTHS[Number(month) - 1];
    return name ? [day && Number(day), name, year].filter(Boolean).join(" ") : match;
  });
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** The page in Tride that shows the whole file or ticket. */
export function sourcePath(projectId: string, citation: Citation): string {
  return citation.ticket_id
    ? `/projects/${projectId}/files/t/${citation.ticket_id}`
    : `/projects/${projectId}/files/${citation.file_id}`;
}

/** The name that decides how the text is shown. A ticket is Markdown, whatever its title says. */
export function textName(citation: Citation): string {
  return citation.ticket_id ? "ticket.md" : citation.filename;
}

export const UNAVAILABLE_SOURCE = "This source is no longer available to you.";

/** The API empties a source that the person can no longer open, and one from a disconnected
 *  folder. It keeps its place, because `[N]` in the answer counts the sources. */
export function isAvailable(citation: Citation): boolean {
  return citation.content !== "";
}
