import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import { ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";

type Json = unknown;
type Path = string[];

const HighlightCtx = createContext<{ highlight: Path | null }>({
  highlight: null,
});

const pathEq = (a: Path, b: Path) =>
  a.length === b.length && a.every((p, i) => p === b[i]);

const pathStartsWith = (prefix: Path, target: Path) =>
  prefix.length <= target.length && prefix.every((p, i) => p === target[i]);

export function JsonTree({
  value,
  defaultExpanded = 2,
  highlightPath = null,
}: {
  value: Json;
  defaultExpanded?: number;
  highlightPath?: Path | null;
}) {
  return (
    <HighlightCtx.Provider value={{ highlight: highlightPath }}>
      <div className="font-mono text-[12px] leading-relaxed">
        <Node
          value={value}
          depth={0}
          path={[]}
          defaultExpanded={defaultExpanded}
        />
      </div>
    </HighlightCtx.Provider>
  );
}

function Node({
  value,
  depth,
  path,
  name,
  defaultExpanded,
}: {
  value: Json;
  depth: number;
  path: Path;
  name?: string;
  defaultExpanded: number;
}) {
  if (value === null)
    return <Leaf name={name} render={<span className="text-muted-foreground">null</span>} />;
  if (typeof value === "boolean")
    return <Leaf name={name} render={<span className="text-warning">{String(value)}</span>} />;
  if (typeof value === "number")
    return <Leaf name={name} render={<span className="text-success">{value}</span>} />;
  if (typeof value === "string") return <StringLeaf name={name} value={value} />;
  if (Array.isArray(value))
    return (
      <Collapsible
        name={name}
        depth={depth}
        path={path}
        defaultExpanded={defaultExpanded}
        open="["
        close="]"
        count={value.length}
        unit="item"
      >
        {value.map((v, i) => (
          <Node
            key={i}
            value={v}
            depth={depth + 1}
            path={[...path, String(i)]}
            name={String(i)}
            defaultExpanded={defaultExpanded}
          />
        ))}
      </Collapsible>
    );
  if (typeof value === "object") {
    const entries = Object.entries(value as Record<string, unknown>);
    return (
      <Collapsible
        name={name}
        depth={depth}
        path={path}
        defaultExpanded={defaultExpanded}
        open="{"
        close="}"
        count={entries.length}
        unit="key"
      >
        {entries.map(([k, v]) => (
          <Node
            key={k}
            value={v}
            depth={depth + 1}
            path={[...path, k]}
            name={k}
            defaultExpanded={defaultExpanded}
          />
        ))}
      </Collapsible>
    );
  }
  return <Leaf name={name} render={<span>{String(value)}</span>} />;
}

function Key({ name }: { name?: string }) {
  if (name === undefined) return null;
  return (
    <>
      <span className="text-primary">
        {/^\d+$/.test(name) ? name : `"${name}"`}
      </span>
      <span className="text-muted-foreground">: </span>
    </>
  );
}

function Leaf({ name, render }: { name?: string; render: React.ReactNode }) {
  return (
    <div className="flex">
      <span className="w-4 shrink-0" />
      <div className="min-w-0 break-words">
        <Key name={name} />
        {render}
      </div>
    </div>
  );
}

function StringLeaf({ name, value }: { name?: string; value: string }) {
  const [expanded, setExpanded] = useState(false);
  const long = value.length > 240;
  const display = !long || expanded ? value : value.slice(0, 240) + "…";
  return (
    <div className="flex">
      <span className="w-4 shrink-0" />
      <div className="min-w-0 break-words">
        <Key name={name} />
        <span className="whitespace-pre-wrap text-foreground">"{display}"</span>
        {long && (
          <button
            onClick={() => setExpanded((v) => !v)}
            className="ml-2 rounded bg-secondary px-1.5 py-0.5 text-[10px] font-sans text-muted-foreground hover:bg-secondary/80"
          >
            {expanded ? "collapse" : `expand (${value.length} chars)`}
          </button>
        )}
      </div>
    </div>
  );
}

function Collapsible({
  name,
  depth,
  path,
  defaultExpanded,
  open,
  close,
  count,
  unit,
  children,
}: {
  name?: string;
  depth: number;
  path: Path;
  defaultExpanded: number;
  open: string;
  close: string;
  count: number;
  unit: string;
  children: React.ReactNode;
}) {
  const { highlight } = useContext(HighlightCtx);
  const inHighlightSubtree = !!highlight && pathStartsWith(path, highlight);
  const isHighlighted = !!highlight && pathEq(path, highlight);

  const [userExpanded, setUserExpanded] = useState(depth < defaultExpanded);
  const expanded = inHighlightSubtree || userExpanded;
  const empty = count === 0;

  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (isHighlighted && ref.current) {
      ref.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [isHighlighted]);

  return (
    <div
      ref={ref}
      className={cn(
        "rounded transition-colors",
        isHighlighted && "bg-primary/10 ring-1 ring-primary/40",
      )}
    >
      <button
        onClick={() => !empty && setUserExpanded((v) => !v)}
        className={cn(
          "flex w-full items-baseline text-left",
          empty && "cursor-default",
        )}
      >
        <ChevronRight
          className={cn(
            "h-3 w-3 shrink-0 translate-y-[2px] text-muted-foreground transition-transform",
            expanded && "rotate-90",
            empty && "opacity-0",
          )}
        />
        <span className="min-w-0">
          <Key name={name} />
          <span className="text-muted-foreground">{open}</span>
          {!expanded && (
            <span className="text-muted-foreground">
              {empty ? "" : ` ${count} ${unit}${count === 1 ? "" : "s"} `}
              {close}
            </span>
          )}
        </span>
      </button>
      {expanded && (
        <>
          <div className="ml-4">{children}</div>
          <div className="flex">
            <span className="w-3 shrink-0" />
            <span className="text-muted-foreground">{close}</span>
          </div>
        </>
      )}
    </div>
  );
}
