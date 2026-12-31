import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { JiraIcon } from "@/components/AppIcons";
import { ExternalLink } from "@/components/ExternalLink";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSaveJiraApp } from "@/hooks/useJira";
import type { JiraApp } from "@/lib/api";

const STATUS = {
  not_set_up: { label: "Not set up", variant: "outline" },
  on: { label: "On", variant: "success" },
  off: { label: "Off", variant: "secondary" },
} as const;

const ATLASSIAN_APPS_URL = "https://developer.atlassian.com/console/myapps/";

const people = (count: number) => (count === 1 ? "1 connected account" : `${count} connected accounts`);

export function JiraAppCard({ app }: { app: JiraApp }) {
  const save = useSaveJiraApp();
  const [setupOpen, setSetupOpen] = useState(false);
  const status = STATUS[app.status];
  const isNew = app.status === "not_set_up";

  const setEnabled = (enabled: boolean) =>
    save.mutate(
      { enabled, client_id: app.client_id, client_secret: null },
      {
        onSuccess: () => toast.success(enabled ? "Jira is on" : "Jira is off"),
        onError: (error) => toast.error("Could not change Jira", { description: error.detail() }),
      },
    );

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 p-4">
      <JiraIcon className="size-7 shrink-0" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-base font-semibold">Jira</h3>
          <Badge variant={status.variant}>{status.label}</Badge>
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          For Jira Cloud. Each person connects their own account under Sources in a project. Tride only reads.
        </p>
        {app.connected_accounts > 0 && (
          <p className="mt-1 text-xs text-muted-foreground">{people(app.connected_accounts)}</p>
        )}
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        {app.status === "on" && (
          <Button type="button" variant="outline" size="sm" disabled={save.isPending} onClick={() => setEnabled(false)}>
            Turn off
          </Button>
        )}
        {app.status === "off" && (
          <Button type="button" size="sm" disabled={save.isPending} onClick={() => setEnabled(true)}>
            Turn on
          </Button>
        )}
        <Button type="button" variant={isNew ? "default" : "outline"} size="sm" onClick={() => setSetupOpen(true)}>
          {isNew ? "Set up" : "Change client"}
        </Button>
      </div>
      <Dialog open={setupOpen} onOpenChange={setSetupOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <JiraSetup app={app} onClose={() => setSetupOpen(false)} />
        </DialogContent>
      </Dialog>
    </div>
  );
}

function JiraSetup({ app, onClose }: { app: JiraApp; onClose: () => void }) {
  const save = useSaveJiraApp();
  const [clientId, setClientId] = useState(app.client_id);
  const [clientSecret, setClientSecret] = useState("");
  const isNew = app.status === "not_set_up";
  const isOtherClient = !isNew && clientId.trim() !== app.client_id;
  const needsSecret = isNew || isOtherClient;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    save.mutate(
      { enabled: isNew || app.status === "on", client_id: clientId, client_secret: clientSecret || null },
      {
        onSuccess: () => {
          toast.success(isNew ? "Jira is on" : "Jira client saved");
          onClose();
        },
      },
    );
  };

  const copyRedirectUri = async () => {
    try {
      await navigator.clipboard.writeText(app.redirect_uri);
      toast.success("Address copied");
    } catch {
      toast.error("Could not copy the address");
    }
  };

  return (
    <form onSubmit={submit} className="min-w-0 space-y-5">
      <DialogHeader>
        <DialogTitle>{isNew ? "Set up Jira" : "Change Jira client"}</DialogTitle>
        <DialogDescription>
          Atlassian needs an app of your company, so people can allow Tride to read their tickets.
        </DialogDescription>
      </DialogHeader>
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        <li>
          Create an OAuth 2.0 integration in the{" "}
          <ExternalLink href={ATLASSIAN_APPS_URL}>Atlassian developer console</ExternalLink>.
        </li>
        <li>
          Under Permissions, add the Jira API with the classic scopes{" "}
          <code className="text-xs">read:jira-work</code> and <code className="text-xs">read:jira-user</code>.
        </li>
        <li>Under Distribution, share the app within your organization.</li>
        <li>Under Authorization, add this callback URL.</li>
      </ol>
      <div className="flex items-center gap-2">
        <Input readOnly value={app.redirect_uri} aria-label="Callback URL" className="font-mono text-xs" />
        <Button type="button" variant="outline" onClick={() => void copyRedirectUri()}>Copy</Button>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="jira-client-id">Client ID</Label>
        <Input
          id="jira-client-id"
          value={clientId}
          onChange={(event) => setClientId(event.target.value)}
          autoComplete="off"
          spellCheck={false}
          required
        />
        <p className="text-xs text-muted-foreground">Under Settings of your app.</p>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="jira-client-secret">Client secret</Label>
        <Input
          id="jira-client-secret"
          type="password"
          value={clientSecret}
          onChange={(event) => setClientSecret(event.target.value)}
          autoComplete="new-password"
          placeholder={needsSecret ? "" : "Saved. Leave empty to keep it."}
          required={needsSecret}
        />
        <p className="text-xs text-muted-foreground">Stored encrypted. Tride never shows it again.</p>
      </div>
      {isOtherClient && app.connected_accounts > 0 && (
        <p role="alert" className="rounded-md border border-warning p-3 text-sm">
          With another client, everybody has to connect their Jira account again.
        </p>
      )}
      {save.isError && <p role="alert" className="text-sm text-destructive">{save.error.detail()}</p>}
      <DialogFooter>
        <Button type="button" variant="ghost" disabled={save.isPending} onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : isNew ? "Save and turn on" : "Save"}
        </Button>
      </DialogFooter>
    </form>
  );
}
