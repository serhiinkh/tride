/**
 * Tiny dual bar visualizing per-ranker rank. Bar length = (N+1 - rank) / N
 * so rank 1 → full bar, missing rank → empty.
 */
export function RankBars({
  vectorRank,
  lexicalRank,
  candidates = 50,
}: {
  vectorRank: number | null;
  lexicalRank: number | null;
  candidates?: number;
}) {
  return (
    <div className="space-y-1 text-[10px]">
      <Bar label="VEC" rank={vectorRank} candidates={candidates} color="bg-primary" />
      <Bar label="BM25" rank={lexicalRank} candidates={candidates} color="bg-warning" />
    </div>
  );
}

function Bar({
  label,
  rank,
  candidates,
  color,
}: {
  label: string;
  rank: number | null;
  candidates: number;
  color: string;
}) {
  const width = rank == null ? 0 : Math.max(4, ((candidates + 1 - rank) / candidates) * 100);
  return (
    <div className="flex items-center gap-2">
      <span className="w-9 font-mono uppercase text-muted-foreground">{label}</span>
      <div className="h-1.5 flex-1 overflow-hidden rounded bg-muted">
        <div
          className={`h-full ${color} transition-all`}
          style={{ width: `${width}%`, opacity: rank == null ? 0.2 : 1 }}
        />
      </div>
      <span className="w-8 text-right font-mono text-muted-foreground">
        {rank == null ? "—" : `#${rank}`}
      </span>
    </div>
  );
}
