import { type FormEvent, useEffect, useState } from "react";
import { toast } from "sonner";

import { GoogleDriveIcon, GoogleIcon } from "@/components/AppIcons";
import { ExternalLink } from "@/components/ExternalLink";
import { HelpTooltip } from "@/components/HelpTooltip";
import { JiraAppCard } from "@/components/JiraAppCard";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useDisconnectGoogleGroups, useGoogleClientCheck, useGoogleDriveApp, useGoogleGroups, useSaveGoogleDriveApp } from "@/hooks/useApps";
import { useJiraApp } from "@/hooks/useJira";
import { api, type GoogleDriveApp } from "@/lib/api";
import {
  GOOGLE_GROUPS,
  googleGroupsConsentError,
  listenForGoogleDriveConsent,
  openGoogleDriveConsent,
} from "@/lib/googleDriveConsent";

const STATUS = {
  not_set_up: { label: "Not set up", variant: "outline" },
  on: { label: "On", variant: "success" },
  off: { label: "Off", variant: "secondary" },
} as const;

const DRIVE_API_URL = "https://console.cloud.google.com/apis/library/drive.googleapis.com";
const ADMIN_API_URL = "https://console.cloud.google.com/apis/library/admin.googleapis.com";
const GOOGLE_CLIENTS_URL = "https://console.cloud.google.com/auth/clients";

const CLIENT_PROBLEMS = {
  refused: "Google does not accept this client, so no folder can sync and nobody can connect a new one. It may have been deleted, or its secret has changed.",
  unreadable: "Tride cannot read the saved client secret, so no folder can sync. This happens when CONNECTOR_TOKEN_SECRET was changed.",
} as const;

const countGroups = (count: number) => (count === 1 ? "1 group" : `${count} groups`);
const folders = (count: number) => (count === 1 ? "1 connected folder" : `${count} connected folders`);

export function AppsSection() {
  const drive = useGoogleDriveApp();
  const jira = useJiraApp();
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
          <GoogleApp app={drive.data} />
        ) : drive.isError ? (
          <p className="p-4 text-sm text-destructive">Failed to load apps: {drive.error.detail()}</p>
        ) : (
          <div className="h-24 animate-pulse bg-muted/20" />
        )}
      </Card>
      <Card className="overflow-hidden p-0">
        {jira.data ? (
          <JiraAppCard app={jira.data} />
        ) : jira.isError ? (
          <p className="p-4 text-sm text-destructive">Failed to load Jira: {jira.error.detail()}</p>
        ) : (
          <div className="h-24 animate-pulse bg-muted/20" />
        )}
      </Card>
    </section>
  );
}

/** One Google client for everything that Tride reads from Google. */
function GoogleApp({ app }: { app: GoogleDriveApp }) {
  const [setupOpen, setSetupOpen] = useState(false);
  const isNew = app.status === "not_set_up";
  const problem = useGoogleClientCheck(app.status === "on").data?.problem;
  return (
    <>
      <div className="flex items-center justify-between gap-3 p-4">
        <GoogleIcon className="size-7 shrink-0" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold">Google</h3>
            {isNew && <Badge variant="outline">Not set up</Badge>}
            {problem && <Badge variant="warning">Needs attention</Badge>}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {isNew
              ? "Lets people connect Google Drive folders. Works with personal accounts and Google Workspace."
              : "Google Drive and Google Groups use the same Google client."}
          </p>
          {problem && (
            <p className="mt-2 text-sm" role="alert">
              {CLIENT_PROBLEMS[problem]}{" "}
              {app.managed_by_server
                ? "Correct the client in the server configuration and restart Tride."
                : "Enter the right client under Change client."}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {app.managed_by_server && (
            <HelpTooltip
              label="Why the client cannot be changed here"
              text="The Google client is set in the server configuration with GOOGLE_DRIVE_CLIENT_ID and GOOGLE_DRIVE_CLIENT_SECRET. To manage it here, remove both and restart Tride."
            />
          )}
          <Button
            type="button"
            variant={isNew ? "default" : "outline"}
            size="sm"
            disabled={app.managed_by_server}
            onClick={() => setSetupOpen(true)}
          >
            {isNew ? "Set up" : "Change client"}
          </Button>
        </div>
      </div>
      {!isNew && (
        <div className="mx-4 mb-4 divide-y rounded-lg border bg-muted/30">
          <div>
            <GoogleDriveRow app={app} />
            <GoogleGroupsSetting driveIsOn={app.status === "on"} />
          </div>
        </div>
      )}
      <Dialog open={setupOpen} onOpenChange={setSetupOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <GoogleSetup app={app} onClose={() => setSetupOpen(false)} />
        </DialogContent>
      </Dialog>
    </>
  );
}

function GoogleDriveRow({ app }: { app: GoogleDriveApp }) {
  const save = useSaveGoogleDriveApp();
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
          <GoogleDriveIcon className="mr-0.5 size-4 shrink-0" />
          <h4 className="text-sm font-medium">Google Drive</h4>
          <Badge variant={status.variant}>{status.label}</Badge>
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          People connect their folders. Tride keeps a copy of the files and never changes them in Drive.
        </p>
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
            <Button type="button" variant="outline" size="sm" onClick={() => setTurnOffOpen(true)}>
              Turn off
            </Button>
          )}
          {app.status === "off" && (
            <Button type="button" size="sm" disabled={save.isPending} onClick={() => setEnabled(true)}>
              Turn on
            </Button>
          )}
        </div>
      )}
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

const GROUPS_STATUS = {
  not_connected: { label: "Not connected", variant: "outline" },
  connected: { label: "Connected", variant: "success" },
  error: { label: "Needs attention", variant: "warning" },
} as const;

/** Part of Google Drive. Without it, a file shared only through a group is hidden from the people in it. */
function GoogleGroupsSetting({ driveIsOn }: { driveIsOn: boolean }) {
  const groups = useGoogleGroups();
  const disconnect = useDisconnectGoogleGroups();
  const [setupOpen, setSetupOpen] = useState(false);
  const [disconnectOpen, setDisconnectOpen] = useState(false);
  const { refetch } = groups;

  useEffect(
    () =>
      listenForGoogleDriveConsent(GOOGLE_GROUPS, (result) => {
        if (result.status === "connected") {
          setSetupOpen(false);
          toast.success("Google Groups is connected");
          void refetch();
        } else {
          toast.error("Google Groups was not connected", { description: googleGroupsConsentError(result.reason) });
        }
      }),
    [refetch],
  );

  if (groups.isError) {
    return <p className="px-4 pb-4 text-sm text-destructive">Failed to load Google Groups: {groups.error.detail()}</p>;
  }
  if (!groups.data) return <div className="h-20 animate-pulse bg-muted/20" />;
  const state = groups.data;
  const status = GROUPS_STATUS[state.status];
  const isConnected = state.status !== "not_connected";
  const hidesFiles = !isConnected && state.groups > 0;

  return (
    <div className="mb-4 ml-6 mr-4 flex flex-col gap-3 border-l-2 pl-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <h5 className="text-sm font-medium">Google Groups</h5>
          <Badge variant="secondary">Beta</Badge>
          <Badge variant={hidesFiles ? "warning" : status.variant}>{status.label}</Badge>
        </div>
        <p className="mt-1 text-xs text-muted-foreground">
          Optional, for Google Workspace. Shows people the files that are shared with a group they are in.
        </p>
        {isConnected && (
          <p className="mt-1 text-xs text-muted-foreground [overflow-wrap:anywhere]">
            Connected with {state.account_email}.{" "}
            {state.checked_at ? `Last checked ${new Date(state.checked_at).toLocaleString()}.` : "Not checked yet."}
          </p>
        )}
        {hidesFiles && (
          <div className="mt-2 inline-flex items-center gap-1 rounded-md border border-warning bg-warning/10 py-1 pl-3 pr-1 text-xs">
            Files shared with groups are not visible
            <HelpTooltip
              label="Why files are not visible"
              text="Some Drive files are shared with a Google group. Tride cannot check who is in the group, so its members may not see these files. To fix this, connect Google Groups."
            />
          </div>
        )}
        {state.unreadable_groups > 0 && (
          <p className="mt-1 text-xs">
            Google does not show the members of {countGroups(state.unreadable_groups)} to this account, for example
            because another company owns them.
          </p>
        )}
        {state.last_error && <p role="alert" className="mt-1 text-xs text-destructive">{state.last_error}</p>}
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        {isConnected && (
          <Button type="button" variant="outline" size="sm" onClick={() => setDisconnectOpen(true)}>
            Disconnect
          </Button>
        )}
        {state.status !== "connected" && (
          <Button type="button" variant="outline" size="sm" disabled={!driveIsOn} onClick={() => setSetupOpen(true)}>
            {isConnected ? "Connect again" : "Connect"}
          </Button>
        )}
      </div>
      <Dialog open={setupOpen} onOpenChange={setSetupOpen}>
        <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-lg">
          <DialogHeader>
            <DialogTitle>Connect Google Groups</DialogTitle>
            <DialogDescription>
              Tride reads who is in the groups that connected files are shared with. It cannot change groups.
            </DialogDescription>
          </DialogHeader>
          <ol className="list-decimal space-y-2 pl-5 text-sm">
            <li>
              Enable the <ExternalLink href={ADMIN_API_URL}>Admin SDK API</ExternalLink> in the Google Cloud
              project of your Google client.
            </li>
            <li>Continue with a Google Workspace administrator who may read groups.</li>
          </ol>
          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => setSetupOpen(false)}>Cancel</Button>
            <Button
              type="button"
              onClick={() => {
                if (!openGoogleDriveConsent(api.admin.googleGroupsConnectUrl)) {
                  toast.error("The Google window was blocked", { description: "Allow pop-ups for Tride and try again." });
                }
              }}
            >
              Continue with Google
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={disconnectOpen} onOpenChange={(open) => !disconnect.isPending && setDisconnectOpen(open)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Disconnect Google Groups?</DialogTitle>
            <DialogDescription>
              People who can open a Drive file only through a group stop seeing it in Tride right away.
              Nothing is deleted, and you can connect groups again.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="ghost" disabled={disconnect.isPending} onClick={() => setDisconnectOpen(false)}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={disconnect.isPending}
              onClick={() =>
                disconnect.mutate(undefined, {
                  onSuccess: () => setDisconnectOpen(false),
                  onError: (error) => toast.error("Could not disconnect Google Groups", { description: error.detail() }),
                })
              }
            >
              {disconnect.isPending ? "Disconnecting…" : "Disconnect"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function GoogleSetup({ app, onClose }: { app: GoogleDriveApp; onClose: () => void }) {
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
          toast.success(isNew ? "Google Drive is on" : "Google client saved");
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
        <DialogTitle>{isNew ? "Set up Google" : "Change Google client"}</DialogTitle>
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
          connect their folders again. Until then, others stop seeing the files after 7 days.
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
