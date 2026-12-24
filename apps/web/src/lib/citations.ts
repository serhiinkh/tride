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
export type CitationCluster = { refs: number[]; text: string };

// One bracket, then more brackets separated only by spaces or commas. The
// separators after the last bracket are not part of the cluster, so the
// space or punctuation that follows a citation stays in the text.
const CLUSTER_RE = /\[[\d,\s]*\d[\d,\s]*\](?:[\s,]*\[[\d,\s]*\d[\d,\s]*\])*/g;

/** Split text into plain strings and citation clusters, in order. */
export function splitCitationText(text: string): Array<string | CitationCluster> {
  const out: Array<string | CitationCluster> = [];
  let last = 0;
  for (const match of text.matchAll(CLUSTER_RE)) {
    const start = match.index ?? 0;
    if (start > last) out.push(text.slice(last, start));
    const refs = [...match[0].matchAll(/\[([\d,\s]+)\]/g)].flatMap((m) =>
      m[1]
        .split(",")
        .map((token) => parseInt(token.trim(), 10))
        .filter((n) => Number.isFinite(n) && n > 0),
    );
    out.push({ refs, text: match[0] });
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
