import { MoreVertical } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { JiraIcon } from "@/components/AppIcons";
import { ConnectedSourceStatusIcon } from "@/components/files/ConnectedSourceStatusIcon";
import { RemoveJiraSourceDialog } from "@/components/JiraSources";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useSyncJiraSource } from "@/hooks/useJira";
import type { JiraSource, JiraSources } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

const ROW = "flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0 transition-colors hover:bg-muted/30";
const LINK = "flex min-w-0 flex-1 items-center gap-3 focus-visible:outline-hidden focus-visible:underline";

/** Jira projects on the Context page, beside the folders of Google Drive. */
export function JiraRootRows({ projectId, jira }: { projectId: string; jira: JiraSources }) {
  return (
    <>
      {jira.needs_account && (
        <div className={ROW}>
          <Link to={`/projects/${projectId}/settings/sources`} className={LINK}>
            <Icon />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium">Jira</span>
              <span className="mt-0.5 block text-xs text-muted-foreground">Connect your account to see the tickets.</span>
            </span>
          </Link>
        </div>
      )}
      {jira.sources.map((source) => (
        <JiraRow key={source.id} projectId={projectId} source={source} isOn={jira.is_on} />
      ))}
    </>
  );
}

function JiraRow({ projectId, source, isOn }: { projectId: string; source: JiraSource; isOn: boolean }) {
  const sync = useSyncJiraSource(projectId);
  const [removeOpen, setRemoveOpen] = useState(false);
  return (
    <div className={ROW}>
      <Link to={`/projects/${projectId}/files/j/${source.id}`} className={LINK}>
        <Icon />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{source.name}</span>
          <span className="mt-0.5 block text-xs text-muted-foreground">
            Jira · {source.ticket_count === 1 ? "1 ticket" : `${source.ticket_count} tickets`} ·{" "}
            {source.last_sync_at
              ? `Synced ${formatRelative(source.last_sync_at)}`
              : source.status === "syncing"
                ? "Reading tickets"
                : "Not synced yet"}
          </span>
          {source.last_error && <span className="mt-1 block text-xs text-destructive">{source.last_error}</span>}
        </span>
      </Link>
      <ConnectedSourceStatusIcon status={isOn ? source.status : "paused"} />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground"
            aria-label={`Actions for ${source.name}`}
          >
            <MoreVertical className="size-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-44">
          <DropdownMenuItem asChild>
            <a href={source.url} target="_blank" rel="noreferrer">Open in Jira</a>
          </DropdownMenuItem>
          <DropdownMenuItem
            disabled={!isOn || sync.isPending || source.status === "syncing"}
            onSelect={() =>
              sync.mutate(source.id, {
                onError: (error) => toast.error("Could not sync Jira", { description: error.detail() }),
              })
            }
          >
            Sync
          </DropdownMenuItem>
          {source.can_remove && (
            <DropdownMenuItem destructive onSelect={() => setRemoveOpen(true)}>Remove</DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <RemoveJiraSourceDialog projectId={projectId} source={source} open={removeOpen} onOpenChange={setRemoveOpen} />
    </div>
  );
}

function Icon() {
  return (
    <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted">
      <JiraIcon className="size-4" />
    </span>
  );
}
