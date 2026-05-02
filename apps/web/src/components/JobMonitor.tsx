import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Loader2 } from "lucide-react";
import { api, type VectorStoreFileOut, type FileOut, type VectorStoreOut } from "@/lib/api";
import { useStore } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { cn, shortId } from "@/lib/utils";

type Job = VectorStoreFileOut & { storeName: string; fileName: string };

export function JobMonitor() {
  const apiKey = useStore((s) => s.apiKey);
  const [open, setOpen] = useState(false);
  const [jobs, setJobs] = useState<Job[]>([]);

  useEffect(() => {
    if (!apiKey) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const stores = await api.listStores();
        const files = await api.listFiles();
        const fileMap = new Map(files.map((f: FileOut) => [f.id, f.filename]));
        const storeMap = new Map(stores.map((s: VectorStoreOut) => [s.id, s.name]));
        const all: Job[] = [];
        for (const s of stores) {
          const vsfs = await api.listVsf(s.id);
          for (const v of vsfs) {
            if (v.status !== "in_progress") continue;
            all.push({
              ...v,
              storeName: storeMap.get(s.id) ?? shortId(s.id),
              fileName: fileMap.get(v.file_id) ?? shortId(v.file_id),
            });
          }
        }
        if (!cancelled) setJobs(all);
      } catch {
        /* ignore — Settings will surface auth errors */
      }
    };
    tick();
    const id = setInterval(tick, 3000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [apiKey]);

  if (!apiKey) return null;
  if (jobs.length === 0 && !open) return null;

  return (
    <div className="fixed bottom-0 right-6 z-40 w-[28rem] max-w-[calc(100vw-3rem)] rounded-t-lg border border-b-0 bg-card shadow-xl">
      <button
        onClick={() => setOpen((o) => !o)}
        className="flex w-full items-center justify-between rounded-t-lg px-4 py-2 text-sm hover:bg-secondary/50"
      >
        <span className="flex items-center gap-2 font-medium">
          {jobs.length > 0 && <Loader2 className="h-4 w-4 animate-spin text-warning" />}
          Job Center
          <span className="text-xs text-muted-foreground">
            ({jobs.length} active)
          </span>
        </span>
        {open ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
      </button>
      <div
        className={cn(
          "overflow-hidden border-t transition-all",
          open ? "max-h-72" : "max-h-0",
        )}
      >
        <div className="max-h-72 space-y-2 overflow-y-auto p-3 scrollbar-thin">
          {jobs.length === 0 ? (
            <div className="py-4 text-center text-xs text-muted-foreground">
              No ingestion jobs in flight.
            </div>
          ) : (
            jobs.map((j) => <JobRow key={j.id} job={j} />)
          )}
        </div>
      </div>
    </div>
  );
}

function JobRow({ job }: { job: Job }) {
  const total = job.pending_chunk_count;
  const phase = total === null ? "Parsing with Docling…" : `Embedding chunks`;
  return (
    <div className="space-y-1 rounded-md border bg-background p-2">
      <div className="flex items-center justify-between gap-2">
        <div className="truncate font-mono text-xs">{job.fileName}</div>
        <Button variant="ghost" size="sm" className="h-6 px-2 text-[10px]">
          {job.storeName}
        </Button>
      </div>
      <div className="flex items-center justify-between text-[11px] text-muted-foreground">
        <span>{phase}</span>
        {total !== null && <span className="font-mono">{total} pending</span>}
      </div>
    </div>
  );
}
