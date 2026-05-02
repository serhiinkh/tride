import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  api,
  type FileOut,
  type VectorStoreFileOut,
  type VectorStoreOut,
} from "@/lib/api";
import { useStore } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { StatusBadge } from "@/components/StatusBadge";
import { formatRelative, shortId } from "@/lib/utils";

type Row = VectorStoreFileOut & { storeName: string; fileName: string };

export function ObservabilityPage() {
  const apiKey = useStore((s) => s.apiKey);
  const [rows, setRows] = useState<Row[]>([]);
  const [refreshing, setRefreshing] = useState(false);

  const refresh = useCallback(async () => {
    if (!apiKey) return;
    setRefreshing(true);
    try {
      const [stores, files] = await Promise.all([
        api.listStores(),
        api.listFiles(),
      ]);
      const fileMap = new Map(files.map((f: FileOut) => [f.id, f.filename]));
      const storeMap = new Map(stores.map((s: VectorStoreOut) => [s.id, s.name]));
      const all: Row[] = [];
      for (const s of stores) {
        const vsfs = await api.listVsf(s.id);
        for (const v of vsfs) {
          all.push({
            ...v,
            storeName: storeMap.get(s.id) ?? shortId(s.id),
            fileName: fileMap.get(v.file_id) ?? shortId(v.file_id),
          });
        }
      }
      all.sort(
        (a, b) =>
          new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
      );
      setRows(all);
    } finally {
      setRefreshing(false);
    }
  }, [apiKey]);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 5000);
    return () => clearInterval(id);
  }, [refresh]);

  const totals = useMemo(() => {
    const t = { in_progress: 0, completed: 0, failed: 0 };
    for (const r of rows) t[r.status]++;
    return t;
  }, [rows]);

  if (!apiKey) {
    return (
      <div className="flex h-full items-center justify-center">
        <p className="text-sm text-muted-foreground">
          Set your API key in Settings to see job activity.
        </p>
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col gap-4 p-6">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-lg font-semibold">Ingestion activity</div>
          <div className="text-xs text-muted-foreground">
            Live-polled every 5 s. Two-stage: Docling parse → embed batches.
          </div>
        </div>
        <Button variant="outline" onClick={refresh} disabled={refreshing}>
          <RefreshCw
            className={refreshing ? "h-4 w-4 animate-spin" : "h-4 w-4"}
          />
          Refresh
        </Button>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <StatCard label="Processing" value={totals.in_progress} variant="warning" />
        <StatCard label="Completed" value={totals.completed} variant="success" />
        <StatCard label="Failed" value={totals.failed} variant="destructive" />
      </div>

      <Card className="flex-1 overflow-hidden p-0">
        <div className="grid grid-cols-[1fr_1fr_8rem_8rem_8rem_10rem] items-center gap-3 border-b px-4 py-2 text-[10px] font-mono uppercase text-muted-foreground">
          <div>File</div>
          <div>Store</div>
          <div>Status</div>
          <div>Pending</div>
          <div>Created</div>
          <div>Completed</div>
        </div>
        <div className="max-h-[calc(100vh-22rem)] overflow-y-auto scrollbar-thin">
          {rows.length === 0 && (
            <div className="py-12 text-center text-sm text-muted-foreground">
              No attachments yet.
            </div>
          )}
          {rows.map((r) => (
            <div
              key={r.id}
              className="grid grid-cols-[1fr_1fr_8rem_8rem_8rem_10rem] items-center gap-3 border-b px-4 py-2 text-xs last:border-b-0"
            >
              <div className="truncate">{r.fileName}</div>
              <div className="truncate">{r.storeName}</div>
              <div>
                <StatusBadge status={r.status} />
              </div>
              <div className="font-mono">
                {r.pending_chunk_count ?? "—"}
              </div>
              <div className="text-muted-foreground">
                {formatRelative(r.created_at)}
              </div>
              <div className="text-muted-foreground">
                {r.completed_at ? formatRelative(r.completed_at) : "—"}
              </div>
              {r.error && (
                <div className="col-span-6 text-[11px] text-destructive">
                  {r.error}
                </div>
              )}
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

function StatCard({
  label,
  value,
  variant,
}: {
  label: string;
  value: number;
  variant: "warning" | "success" | "destructive";
}) {
  return (
    <Card className="p-4">
      <div className="flex items-center justify-between">
        <Badge variant={variant}>{label}</Badge>
        <span className="font-mono text-2xl font-semibold">{value}</span>
      </div>
    </Card>
  );
}
