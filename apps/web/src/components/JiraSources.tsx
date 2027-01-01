import { MoreVertical } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { JiraIcon } from "@/components/AppIcons";
import { ExternalLink } from "@/components/ExternalLink";
import { SelectionCheckbox } from "@/components/files/SelectionCheckbox";
import { SourceAppCard } from "@/components/SourceAppCard";
import { SourceStatusBadge } from "@/components/SourceStatusBadge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import {
  useAddJiraProjects,
  useDisconnectJiraAccount,
  useJiraAccount,
  useJiraProjects,
  useRemoveJiraSource,
  useSyncJiraSource,
} from "@/hooks/useJira";
import { api, type JiraProject, type JiraSource, type JiraSources } from "@/lib/api";
import { jiraConsentError, listenForJiraConsent, openJiraConsent } from "@/lib/jiraConsent";
import { formatRelative } from "@/lib/utils";

// Matches the API's limit per request.
const MAX_SELECTED = 25;

/** The sign-in of one person, and the choice of Jira projects after it. */
function useJiraConnection() {
  const qc = useQueryClient();
  const account = useJiraAccount();
  const [isChoosing, setIsChoosing] = useState(false);
  const chooseAfterSignIn = useRef(false);

  useEffect(
    () =>
      listenForJiraConsent((result) => {
        if (result.status !== "connected") {
          toast.error("Jira was not connected", { description: jiraConsentError(result.reason) });
          return;
        }
        void qc.invalidateQueries({ queryKey: ["jira-account"] });
        void qc.invalidateQueries({ queryKey: ["projects"] });
        if (chooseAfterSignIn.current) setIsChoosing(true);
        else toast.success("Jira is connected", { description: "Your tickets appear after the next sync." });
      }),
    [qc],
  );

  // The popup must open inside the click handler, before any await.
  const signIn = (thenChoose: boolean) => {
    chooseAfterSignIn.current = thenChoose;
    if (!openJiraConsent(api.jiraAccount.connectUrl)) {
      toast.error("The Atlassian window was blocked", { description: "Allow pop-ups for Tride and try again." });
    }
  };

  return {
    account: account.data,
    isChoosing,
    setIsChoosing,
    signIn: () => signIn(false),
    addProjects: () => (account.data?.status === "connected" ? setIsChoosing(true) : signIn(true)),
  };
}

/** Jira on the Sources page: the person's own account and the Jira projects they can see. */
export function JiraSourcesCard({ projectId, jira }: { projectId: string; jira: JiraSources }) {
  const connection = useJiraConnection();
  const [disconnectOpen, setDisconnectOpen] = useState(false);
  const { account } = connection;
  const isConnected = account?.status === "connected";
  const description = !jira.is_on
    ? "Jira is turned off, so nothing syncs. After 7 days its tickets are hidden."
    : isConnected
      ? `Connected as ${account.name} on ${account.sites.join(", ")}`
      : jira.needs_account
        ? "This project uses Jira. Connect your account to see its tickets."
        : "Bring tickets into this project. Everybody sees only the tickets they can see in Jira.";

  return (
    <>
      <SourceAppCard
        icon={<JiraIcon className="size-7 shrink-0" />}
        name="Jira"
        description={description}
        problem={account?.last_error}
        actions={
          account && (
            <>
              {jira.is_on &&
                (isConnected ? (
                  <Button type="button" variant="outline" size="sm" onClick={connection.addProjects}>
                    Add projects
                  </Button>
                ) : (
                  <Button
                    type="button"
                    size="sm"
                    onClick={jira.needs_account ? connection.signIn : connection.addProjects}
                  >
                    {account.status === "error" ? "Connect again" : "Connect"}
                  </Button>
                ))}
              {account.status !== "not_connected" && (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button type="button" variant="ghost" size="icon" className="h-8 w-8" aria-label="Actions for Jira">
                      <MoreVertical className="size-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem destructive onSelect={() => setDisconnectOpen(true)}>
                      Disconnect your account
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </>
          )
        }
      >
        {jira.sources.map((source) => (
          <JiraSourceRow key={source.id} projectId={projectId} source={source} isOn={jira.is_on} />
        ))}
      </SourceAppCard>
      <JiraProjectChooser
        projectId={projectId}
        open={connection.isChoosing}
        onOpenChange={connection.setIsChoosing}
      />
      <DisconnectAccountDialog open={disconnectOpen} onOpenChange={setDisconnectOpen} />
    </>
  );
}

function DisconnectAccountDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const disconnect = useDisconnectJiraAccount();
  return (
    <Dialog open={open} onOpenChange={(next) => !disconnect.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Disconnect your Jira account?</DialogTitle>
          <DialogDescription>
            You will no longer see Jira tickets in any project. Other members keep theirs. You can connect again.
          </DialogDescription>
        </DialogHeader>
        <p className="text-sm text-muted-foreground">
          To remove Tride at Atlassian too, open{" "}
          <ExternalLink href="https://id.atlassian.com/manage-profile/apps">your connected apps</ExternalLink>.
        </p>
        <DialogFooter>
          <Button type="button" variant="ghost" disabled={disconnect.isPending} onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={disconnect.isPending}
            onClick={() =>
              disconnect.mutate(undefined, {
                onSuccess: () => onOpenChange(false),
                onError: (error) => toast.error("Could not disconnect Jira", { description: error.detail() }),
              })
            }
          >
            {disconnect.isPending ? "Disconnecting…" : "Disconnect"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const keyOf = (project: JiraProject) => `${project.site_id}:${project.id}`;

function JiraProjectChooser({
  projectId,
  open,
  onOpenChange,
}: {
  projectId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const projects = useJiraProjects(projectId, open);
  const add = useAddJiraProjects(projectId);
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());

  useEffect(() => {
    if (!open) return;
    setSearch("");
    setSelected(new Set());
  }, [open]);

  const all = useMemo(() => projects.data ?? [], [projects.data]);
  const hasSeveralSites = new Set(all.map((project) => project.site_id)).size > 1;
  const wanted = search.trim().toLowerCase();
  const shown = all.filter((project) => `${project.key} ${project.name}`.toLowerCase().includes(wanted));

  const toggle = (key: string) => {
    const next = new Set(selected);
    if (!next.delete(key) && next.size < MAX_SELECTED) next.add(key);
    setSelected(next);
  };

  const submit = () =>
    add.mutate(
      all.filter((project) => selected.has(keyOf(project))),
      {
        onSuccess: () => {
          toast.success(selected.size === 1 ? "Jira project connected" : "Jira projects connected", {
            description: "Tride is reading the tickets.",
          });
          onOpenChange(false);
        },
      },
    );

  return (
    <Dialog open={open} onOpenChange={(next) => !add.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Choose Jira projects</DialogTitle>
          <DialogDescription>
            Every member connects their own account and sees only the tickets they can see in Jira.
          </DialogDescription>
        </DialogHeader>
        <Input
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="Search by name or key"
          aria-label="Search Jira projects"
        />
        <div className="h-72 overflow-y-auto rounded-md border">
          {projects.isPending ? (
            <p className="p-4 text-sm text-muted-foreground">Loading your Jira projects…</p>
          ) : projects.isError ? (
            <p role="alert" className="p-4 text-sm text-destructive">{projects.error.detail()}</p>
          ) : shown.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">
              {all.length === 0 ? "Your account can open no Jira project." : "No project matches."}
            </p>
          ) : (
            <ul className="divide-y">
              {shown.map((project) => {
                const key = keyOf(project);
                return (
                  <li key={key} className="flex items-center gap-3 px-4 py-2.5">
                    {project.is_added ? (
                      <span className="size-4 shrink-0" />
                    ) : (
                      <SelectionCheckbox
                        checked={selected.has(key)}
                        alwaysVisible
                        onChange={() => toggle(key)}
                        ariaLabel={`Select ${project.name}`}
                      />
                    )}
                    <button
                      type="button"
                      disabled={project.is_added}
                      onClick={() => toggle(key)}
                      className="min-w-0 flex-1 text-left"
                    >
                      <span className="block truncate text-sm">{project.name}</span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {project.key}
                        {hasSeveralSites && ` · ${project.site_name}`}
                      </span>
                    </button>
                    {project.is_added && <Badge variant="outline">Added</Badge>}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
        {selected.size === MAX_SELECTED && (
          <p className="text-xs text-muted-foreground">You can connect up to {MAX_SELECTED} projects at once.</p>
        )}
        {add.isError && <p role="alert" className="text-sm text-destructive">{add.error.detail()}</p>}
        <DialogFooter>
          <Button type="button" variant="ghost" disabled={add.isPending} onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="button" disabled={selected.size === 0 || add.isPending} onClick={submit}>
            {add.isPending ? "Connecting…" : selected.size > 1 ? `Connect ${selected.size} projects` : "Connect project"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function JiraSourceRow({ projectId, source, isOn }: { projectId: string; source: JiraSource; isOn: boolean }) {
  const sync = useSyncJiraSource(projectId);
  const [removeOpen, setRemoveOpen] = useState(false);
  const isSyncing = source.status === "syncing" || sync.isPending;
  return (
    <div className="flex flex-col gap-3 border-b p-4 last:border-b-0 lg:flex-row lg:items-center lg:justify-between">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <p className="truncate text-sm font-medium">{source.name}</p>
          <SourceStatusBadge status={isOn ? source.status : "paused"} />
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          {source.key} · {source.ticket_count === 1 ? "1 ticket" : `${source.ticket_count} tickets`}
          {source.last_sync_at ? ` · Last synced ${formatRelative(source.last_sync_at)}` : " · No successful sync yet"}
        </p>
        {source.last_error && <p className="mt-1 text-xs text-destructive">{source.last_error}</p>}
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        <Button asChild variant="ghost" size="sm">
          <Link to={`/projects/${projectId}/files/j/${source.id}`}>View tickets</Link>
        </Button>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={!isOn || isSyncing}
          onClick={() =>
            sync.mutate(source.id, {
              onError: (error) => toast.error("Could not sync Jira", { description: error.detail() }),
            })
          }
        >
          {isSyncing ? "Syncing…" : "Sync now"}
        </Button>
        {source.can_remove && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-8 w-8"
                aria-label={`Actions for ${source.name}`}
              >
                <MoreVertical className="size-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem destructive onSelect={() => setRemoveOpen(true)}>
                Remove
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
      <RemoveJiraSourceDialog projectId={projectId} source={source} open={removeOpen} onOpenChange={setRemoveOpen} />
    </div>
  );
}

type SourceDialogProps = {
  projectId: string;
  source: JiraSource;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

export function RemoveJiraSourceDialog({ projectId, source, open, onOpenChange }: SourceDialogProps) {
  const remove = useRemoveJiraSource(projectId);
  return (
    <Dialog open={open} onOpenChange={(next) => !remove.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Remove this Jira project?</DialogTitle>
          <DialogDescription>
            <span className="font-semibold text-foreground">{source.name}</span> and its tickets are removed from this
            project for every member. Nothing changes in Jira, and you can connect it again.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="ghost" disabled={remove.isPending} onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={remove.isPending}
            onClick={() =>
              remove.mutate(source.id, {
                onSuccess: () => {
                  toast.success("Jira project removed");
                  onOpenChange(false);
                },
                onError: (error) => toast.error("Could not remove the Jira project", { description: error.detail() }),
              })
            }
          >
            {remove.isPending ? "Removing…" : "Remove"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
