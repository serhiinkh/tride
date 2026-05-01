import { useEffect, useMemo, useState } from "react";
import { Loader2, SendHorizonal } from "lucide-react";
import {
  api,
  ApiError,
  type HitOut,
  type QueryResponse,
  type SearchResponse,
  type VectorStoreOut,
} from "@/lib/api";
import { useStore } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { JsonTree } from "@/components/JsonTree";
import { cn, shortId } from "@/lib/utils";

export function SearchPage() {
  const apiKey = useStore((s) => s.apiKey);
  const selectedStoreIds = useStore((s) => s.selectedStoreIds);
  const toggleStore = useStore((s) => s.toggleStore);

  const [stores, setStores] = useState<VectorStoreOut[]>([]);
  const [query, setQuery] = useState("");
  const [topK, setTopK] = useState(5);
  const [threshold, setThreshold] = useState(0);
  const [filterText, setFilterText] = useState("");
  const [generateAnswer, setGenerateAnswer] = useState(true);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState<SearchResponse | null>(null);
  const [rag, setRag] = useState<QueryResponse | null>(null);
  const [pinnedCitation, setPinnedCitation] = useState<number | null>(null);

  useEffect(() => {
    if (!apiKey) return;
    api.listStores().then(setStores).catch(() => {
      /* surfaced when user submits */
    });
  }, [apiKey]);

  const submit = async () => {
    setError(null);
    setSearch(null);
    setRag(null);
    if (selectedStoreIds.length === 0) {
      setError("Select at least one vector store.");
      return;
    }
    if (!query.trim()) return;

    let filter: Record<string, unknown> | null = null;
    if (filterText.trim()) {
      try {
        filter = JSON.parse(filterText);
      } catch {
        setError("Filter is not valid JSON.");
        return;
      }
    }

    setBusy(true);
    setPinnedCitation(null);
    try {
      const searchRes = await api.search({
        vector_store_ids: selectedStoreIds,
        query,
        top_k: topK,
        score_threshold: threshold,
        filter,
      });
      setSearch(searchRes);

      if (generateAnswer && searchRes.hits.length > 0) {
        const ragRes = await api.query({
          query,
          hits: searchRes.hits,
        });
        setRag(ragRes);
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : (e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const highlightPath = useMemo<string[] | null>(() => {
    if (pinnedCitation == null || !search) return null;
    const idx = pinnedCitation - 1;
    if (idx < 0 || idx >= search.hits.length) return null;
    return ["hits", String(idx)];
  }, [pinnedCitation, search]);

  if (!apiKey) {
    return <EmptyState message="Set your API key in Settings to start querying." />;
  }

  return (
    <div className="grid h-full grid-cols-[20rem_1fr] gap-0">
      {/* ---- left pane: query controller ---- */}
      <div className="flex flex-col gap-4 overflow-y-auto border-r p-4 scrollbar-thin">
        <ToggleRow
          label="Generate answer (RAG)"
          hint="Chains /v1/search → /v1/query"
          on={generateAnswer}
          onChange={setGenerateAnswer}
        />

        <div>
          <Label>Vector Stores</Label>
          <div className="mt-1.5 space-y-1 rounded-md border p-2">
            {stores.length === 0 ? (
              <div className="px-2 py-3 text-xs text-muted-foreground">
                No stores yet. Create one in the Data Library.
              </div>
            ) : (
              stores.map((s) => (
                <label
                  key={s.id}
                  className="flex cursor-pointer items-center gap-2 rounded px-2 py-1 text-sm hover:bg-secondary/50"
                >
                  <input
                    type="checkbox"
                    className="h-3.5 w-3.5 accent-primary"
                    checked={selectedStoreIds.includes(s.id)}
                    onChange={() => toggleStore(s.id)}
                  />
                  <span className="flex-1 truncate">{s.name}</span>
                  <span className="font-mono text-[10px] text-muted-foreground">
                    {shortId(s.id)}
                  </span>
                </label>
              ))
            )}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <div>
            <Label>Top K</Label>
            <Input
              type="number"
              min={1}
              max={50}
              value={topK}
              onChange={(e) => setTopK(parseInt(e.target.value || "5", 10))}
              className="mt-1.5"
            />
          </div>
          <div>
            <Label>Score ≥</Label>
            <Input
              type="number"
              step="0.001"
              value={threshold}
              onChange={(e) => setThreshold(parseFloat(e.target.value || "0"))}
              className="mt-1.5"
            />
          </div>
        </div>

        <div>
          <Label>Filter (JSON over VSF.attributes)</Label>
          <Textarea
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder={`{"eq":{"key":"lang","value":"en"}}`}
            className="mt-1.5 min-h-[120px] font-mono text-xs"
          />
        </div>
      </div>

      {/* ---- right pane: query + results ---- */}
      <div className="flex h-full flex-col overflow-hidden">
        <div className="border-b p-4">
          <div className="relative">
            <Textarea
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if ((e.metaKey || e.ctrlKey) && e.key === "Enter") submit();
              }}
              placeholder="Ask a question. ⌘/Ctrl + Enter to send."
              className="min-h-[88px] resize-none pr-14 text-sm"
            />
            <Button
              onClick={submit}
              disabled={busy || !query.trim()}
              size="icon"
              className="absolute bottom-2 right-2 h-9 w-9"
              aria-label="Send"
            >
              {busy ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <SendHorizonal className="h-4 w-4" />
              )}
            </Button>
          </div>
          {error && (
            <div className="mt-2 rounded-md border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {error}
            </div>
          )}
        </div>

        <div className="scrollbar-stable flex-1 space-y-4 overflow-y-scroll p-4 scrollbar-thin">
          {!search && !busy && (
            <EmptyState message="Run a query to see explainable retrieval results." />
          )}
          {rag && (
            <AnswerCard
              rag={rag}
              hits={search?.hits ?? []}
              pinned={pinnedCitation}
              onTogglePin={(n) =>
                setPinnedCitation((p) => (p === n ? null : n))
              }
            />
          )}
          {search && (
            <Card className="p-4">
              <div className="mb-3 flex items-center justify-between">
                <div className="text-xs uppercase tracking-wide text-muted-foreground">
                  Search results
                </div>
                <Badge variant="outline" className="font-mono text-[10px]">
                  POST /v1/search · {search.hits.length} hits
                </Badge>
              </div>
              <JsonTree value={search} highlightPath={highlightPath} />
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}

function ToggleRow({
  label,
  hint,
  on,
  onChange,
}: {
  label: string;
  hint?: string;
  on: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <button
      onClick={() => onChange(!on)}
      className="flex items-center justify-between rounded-md border px-3 py-2 text-left hover:bg-secondary/40"
    >
      <span className="min-w-0">
        <div className="text-xs font-medium">{label}</div>
        {hint && (
          <div className="text-[10px] text-muted-foreground">{hint}</div>
        )}
      </span>
      <Badge variant={on ? "default" : "outline"}>{on ? "ON" : "OFF"}</Badge>
    </button>
  );
}

function AnswerCard({
  rag,
  hits,
  pinned,
  onTogglePin,
}: {
  rag: QueryResponse;
  hits: HitOut[];
  pinned: number | null;
  onTogglePin: (n: number) => void;
}) {
  const parts = rag.answer.split(/(\[\d+\])/g);
  return (
    <Card className="p-4">
      <div className="flex items-center justify-between text-xs uppercase tracking-wide text-muted-foreground">
        <span>Answer</span>
        {pinned != null && (
          <span className="font-mono text-[10px] normal-case">
            pinned [{pinned}] · click again to unpin
          </span>
        )}
      </div>
      <div className="mt-2 whitespace-pre-wrap text-sm leading-relaxed">
        {parts.map((p, i) => {
          const m = p.match(/^\[(\d+)\]$/);
          if (!m) return <span key={i}>{p}</span>;
          const n = parseInt(m[1], 10);
          const hit = hits[n - 1];
          if (!hit) {
            return (
              <span
                key={i}
                className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-muted px-1 align-middle text-[10px] font-semibold text-muted-foreground"
              >
                {m[1]}
              </span>
            );
          }
          return (
            <CitationChip
              key={i}
              n={n}
              hit={hit}
              pinned={pinned === n}
              onClick={() => onTogglePin(n)}
            />
          );
        })}
      </div>
    </Card>
  );
}

function CitationChip({
  n,
  hit,
  pinned,
  onClick,
}: {
  n: number;
  hit: HitOut;
  pinned: boolean;
  onClick: () => void;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={onClick}
          className={cn(
            "mx-0.5 inline-flex h-5 min-w-5 cursor-pointer items-center justify-center rounded px-1 align-middle text-[10px] font-semibold transition-colors",
            pinned
              ? "bg-primary text-primary-foreground ring-2 ring-primary/40"
              : "bg-primary/15 text-primary hover:bg-primary/30",
          )}
        >
          {n}
        </button>
      </TooltipTrigger>
      <TooltipContent
        side="bottom"
        align="start"
        sideOffset={6}
        className="max-w-md p-0"
      >
        <CitationPreview n={n} hit={hit} />
      </TooltipContent>
    </Tooltip>
  );
}

function CitationPreview({ n, hit }: { n: number; hit: HitOut }) {
  return (
    <div className="space-y-1.5 px-3 py-2 text-[11px]">
      <div className="flex items-center gap-2 text-muted-foreground">
        <span className="rounded bg-primary/15 px-1 font-mono font-semibold text-primary">
          [{n}]
        </span>
        <span className="font-mono">score {hit.score.toFixed(4)}</span>
        <span>·</span>
        <span className="font-mono">vec {hit.vector_rank ?? "—"}</span>
        <span>·</span>
        <span className="font-mono">lex {hit.lexical_rank ?? "—"}</span>
        {hit.page_no != null && (
          <>
            <span>·</span>
            <span className="font-mono">p.{hit.page_no}</span>
          </>
        )}
      </div>
      <div className="font-mono text-[10px] text-muted-foreground">
        file {shortId(hit.file_id)}
      </div>
      <div className="max-h-56 overflow-y-auto whitespace-pre-wrap leading-relaxed text-foreground scrollbar-thin">
        {hit.content.length > 600
          ? hit.content.slice(0, 600).trimEnd() + "…"
          : hit.content}
      </div>
    </div>
  );
}

function EmptyState({ message }: { message: string }) {
  return (
    <div className="flex h-full items-center justify-center">
      <div className="max-w-sm text-center text-sm text-muted-foreground">
        {message}
      </div>
    </div>
  );
}
