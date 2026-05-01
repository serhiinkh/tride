import {
  Database,
  MessageSquareText,
  Activity,
  Settings as SettingsIcon,
  Sparkles,
} from "lucide-react";
import { useStore, type View } from "@/lib/store";
import { cn } from "@/lib/utils";

const ITEMS: { view: View; label: string; icon: typeof Database }[] = [
  { view: "search", label: "Search", icon: MessageSquareText },
  { view: "library", label: "Data Library", icon: Database },
  { view: "observability", label: "Observability", icon: Activity },
  { view: "settings", label: "Settings", icon: SettingsIcon },
];

export function Sidebar() {
  const view = useStore((s) => s.view);
  const setView = useStore((s) => s.setView);

  return (
    <aside className="flex w-56 shrink-0 flex-col border-r bg-card">
      <div className="flex h-14 items-center gap-2 border-b px-4">
        <div className="flex h-8 w-8 items-center justify-center rounded-md bg-primary/15 text-primary">
          <Sparkles className="h-4 w-4" />
        </div>
        <div>
          <div className="text-sm font-semibold leading-tight">RAG Engine</div>
          <div className="text-[10px] uppercase tracking-wider text-muted-foreground">
            Reference UI
          </div>
        </div>
      </div>
      <nav className="flex-1 space-y-1 p-2">
        {ITEMS.map(({ view: v, label, icon: Icon }) => (
          <button
            key={v}
            onClick={() => setView(v)}
            className={cn(
              "flex w-full items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
              v === view
                ? "bg-secondary text-secondary-foreground"
                : "text-muted-foreground hover:bg-secondary/50 hover:text-foreground",
            )}
          >
            <Icon className="h-4 w-4" />
            {label}
          </button>
        ))}
      </nav>
      <div className="border-t p-3 text-[10px] font-mono text-muted-foreground">
        v0.1.0 · pgvector + Gemini
      </div>
    </aside>
  );
}
