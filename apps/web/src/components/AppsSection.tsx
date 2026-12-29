import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useGoogleDriveApp, useSaveGoogleDriveApp } from "@/hooks/useApps";
import type { GoogleDriveApp } from "@/lib/api";

const STATUS = {
  not_set_up: { label: "Not set up", variant: "outline" },
  on: { label: "On", variant: "success" },
  off: { label: "Off", variant: "secondary" },
} as const;

const DRIVE_API_URL = "https://console.cloud.google.com/apis/library/drive.googleapis.com";
const GOOGLE_CLIENTS_URL = "https://console.cloud.google.com/auth/clients";

const folders = (count: number) => (count === 1 ? "1 connected folder" : `${count} connected folders`);

export function AppsSection() {
  const drive = useGoogleDriveApp();
  return (
    <section className="space-y-4" aria-labelledby="apps-heading">
      <div>
        <h2 id="apps-heading" className="text-base font-semibold">Apps</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">
          Choose which apps people can connect to their projects.
        </p>
      </div>
      <Card className="overflow-hidden p-0">
        {drive.data ? (
          <GoogleDriveRow app={drive.data} />
        ) : drive.isError ? (
          <p className="p-4 text-sm text-destructive">Failed to load apps: {drive.error.detail()}</p>
        ) : (
          <div className="h-24 animate-pulse bg-muted/20" />
        )}
      </Card>
    </section>
  );
}

function GoogleDriveRow({ app }: { app: GoogleDriveApp }) {
  const save = useSaveGoogleDriveApp();
  const [setupOpen, setSetupOpen] = useState(false);
  const [turnOffOpen, setTurnOffOpen] = useState(false);
  const status = STATUS[app.status];

  const setEnabled = (enabled: boolean) =>
    save.mutate(
      { enabled, client_id: app.client_id, client_secret: null },
      {
        onSuccess: () => {
          setTurnOffOpen(false);
          toast.success(enabled ? "Google Drive is on" : "Google Drive is off");
        },
        onError: (error) => toast.error("Could not change Google Drive", { description: error.detail() }),
      },
    );

  return (
    <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-medium">Google Drive</h3>
          <Badge variant={status.variant}>{status.label}</Badge>
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          People connect their folders. Tride keeps a copy of the files and never changes them in Drive.
        </p>
        {app.managed_by_server && (
          <p className="mt-1 text-xs text-muted-foreground">
            Set in the server configuration. It can only be changed there.
          </p>
        )}
        {app.connected_folders > 0 && (
          <p className="mt-1 text-xs text-muted-foreground">
            {folders(app.connected_folders)}
            {app.status === "on" ? "" : ". Syncing is paused."}
          </p>
        )}
      </div>
      {!app.managed_by_server && (
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          {app.status === "on" && (
            <Button type="button" variant="ghost" size="sm" onClick={() => setTurnOffOpen(true)}>
              Turn off
            </Button>
          )}
          {app.status === "off" && (
            <Button type="button" size="sm" disabled={save.isPending} onClick={() => setEnabled(true)}>
              Turn on
            </Button>
          )}
          <Button
            type="button"
            variant={app.status === "not_set_up" ? "default" : "outline"}
            size="sm"
            onClick={() => setSetupOpen(true)}
          >
            {app.status === "not_set_up" ? "Set up" : "Change client"}
          </Button>
        </div>
      )}
      <Dialog open={setupOpen} onOpenChange={setSetupOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <GoogleDriveSetup app={app} onClose={() => setSetupOpen(false)} />
        </DialogContent>
      </Dialog>
      <Dialog open={turnOffOpen} onOpenChange={(open) => !save.isPending && setTurnOffOpen(open)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Turn off Google Drive?</DialogTitle>
            <DialogDescription>
              Nobody can connect new folders, and syncing pauses. Tride also stops checking who
              can open the files, so after 7 days only the person who connected a folder still sees them.
              Syncing continues when you turn it on again.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="ghost" disabled={save.isPending} onClick={() => setTurnOffOpen(false)}>
              Cancel
            </Button>
            <Button type="button" disabled={save.isPending} onClick={() => setEnabled(false)}>
              {save.isPending ? "Turning off…" : "Turn off"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function GoogleDriveSetup({ app, onClose }: { app: GoogleDriveApp; onClose: () => void }) {
  const save = useSaveGoogleDriveApp();
  const [clientId, setClientId] = useState(app.client_id);
  const [clientSecret, setClientSecret] = useState("");
  const isNew = app.status === "not_set_up";
  const isOtherClient = !isNew && clientId.trim() !== app.client_id;
  const needsSecret = isNew || isOtherClient;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    save.mutate(
      {
        enabled: isNew || app.status === "on",
        client_id: clientId,
        client_secret: clientSecret || null,
      },
      {
        onSuccess: () => {
          toast.success(isNew ? "Google Drive is on" : "Google Drive client saved");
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
        <DialogTitle>{isNew ? "Set up Google Drive" : "Change Google Drive client"}</DialogTitle>
        <DialogDescription>
          Google needs an OAuth client, so people can allow Tride to read their folders.
        </DialogDescription>
      </DialogHeader>
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        <li>
          Enable the <ExternalLink href={DRIVE_API_URL}>Google Drive API</ExternalLink> in your
          Google Cloud project.
        </li>
        <li>
          Create a client on the <ExternalLink href={GOOGLE_CLIENTS_URL}>Google clients page</ExternalLink>.
          Choose the type Web application.
        </li>
        <li>Add this address under Authorized redirect URIs.</li>
      </ol>
      <div className="flex items-center gap-2">
        <Input readOnly value={app.redirect_uri} aria-label="Redirect address" className="font-mono text-xs" />
        <Button type="button" variant="outline" onClick={() => void copyRedirectUri()}>Copy</Button>
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="drive-client-id">Client ID</Label>
        <Input
          id="drive-client-id"
          value={clientId}
          onChange={(event) => setClientId(event.target.value)}
          autoComplete="off"
          spellCheck={false}
          required
        />
      </div>
      <div className="space-y-1.5">
        <Label htmlFor="drive-client-secret">Client secret</Label>
        <Input
          id="drive-client-secret"
          type="password"
          value={clientSecret}
          onChange={(event) => setClientSecret(event.target.value)}
          autoComplete="new-password"
          placeholder={needsSecret ? "" : "Saved. Leave empty to keep it."}
          required={needsSecret}
        />
        <p className="text-xs text-muted-foreground">Stored encrypted. Tride never shows it again.</p>
      </div>
      {isOtherClient && app.connected_folders > 0 && (
        <p role="alert" className="rounded-md border border-warning p-3 text-sm">
          With another client, {folders(app.connected_folders)} will stop syncing. People have to
          connect their folders again. Files that are already in Tride stay.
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

function ExternalLink({ href, children }: { href: string; children: string }) {
  return (
    <a href={href} target="_blank" rel="noreferrer" className="underline underline-offset-4">
      {children}
    </a>
  );
}
