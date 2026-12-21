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
