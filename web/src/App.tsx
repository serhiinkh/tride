import { TooltipProvider } from "@/components/ui/tooltip";
import { Sidebar } from "@/components/Sidebar";
import { JobMonitor } from "@/components/JobMonitor";
import { useStore } from "@/lib/store";
import { SearchPage } from "@/pages/Search";
import { DataLibraryPage } from "@/pages/DataLibrary";
import { ObservabilityPage } from "@/pages/Observability";
import { SettingsPage } from "@/pages/Settings";

export function App() {
  const view = useStore((s) => s.view);

  return (
    <TooltipProvider delayDuration={200}>
      <div className="flex h-screen w-screen overflow-hidden">
        <Sidebar />
        <main className="relative flex-1 overflow-hidden">
          {view === "search" && <SearchPage />}
          {view === "library" && <DataLibraryPage />}
          {view === "observability" && <ObservabilityPage />}
          {view === "settings" && <SettingsPage />}
        </main>
        <JobMonitor />
      </div>
    </TooltipProvider>
  );
}
