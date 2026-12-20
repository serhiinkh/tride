import { zodResolver } from "@hookform/resolvers/zod";
import { MoreVertical } from "lucide-react";

import { forwardRef, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { DeleteProjectDialog } from "@/components/DeleteProjectDialog";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { ProjectMembersSection } from "@/components/ProjectMembersSection";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  useConnectedSources,
  useCreateGoogleDriveSources,
  useDisconnectConnectedSource,
  useExchangeGoogleDriveCode,
  useGoogleDrivePickerConfig,
  useSyncConnectedSource,
} from "@/hooks/useConnectedSources";
import { useConnectedApps, useRevokeConnectedApp } from "@/hooks/useOAuth";
import { useProject, useUpdateProject } from "@/hooks/useProjects";
import type { ConnectedSource, OAuthConnectedApp } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

declare global {
  interface Window {
    gapi?: {
      load: (library: string, callback: () => void) => void;
    };
    google?: {
      accounts?: {
        oauth2?: {
          initCodeClient: (config: {
            client_id: string;
            scope: string;
            ux_mode: "popup";
            prompt?: string;
            include_granted_scopes?: boolean;
            callback: (response: { code?: string; error?: string }) => void;
          }) => { requestCode: () => void };
        };
      };
      picker?: {
        Action: { PICKED: string; CANCEL: string };
        DocsView: new (viewId: string) => {
          setIncludeFolders: (value: boolean) => unknown;
          setSelectFolderEnabled: (value: boolean) => unknown;
          setMode: (mode: string) => unknown;
        };
        DocsViewMode: { LIST: string };
        Document: { ID: string; NAME: string };
        Feature: { MULTISELECT_ENABLED: string; NAV_HIDDEN: string };
        PickerBuilder: new () => {
          addView: (view: unknown) => unknown;
          enableFeature: (feature: string) => unknown;
          setAppId: (appId: string) => unknown;
          setCallback: (callback: (data: Record<string, unknown>) => void) => unknown;
          setDeveloperKey: (apiKey: string) => unknown;
          setOAuthToken: (token: string) => unknown;
          setTitle: (title: string) => unknown;
          build: () => { setVisible: (visible: boolean) => void };
        };
        Response: { ACTION: string; DOCUMENTS: string };
        ViewId: { FOLDERS: string };
      };
    };
  }
}

const schema = z.object({
  name: z.string().min(1, "name is required").max(255),
  description: z.string().max(2000).optional(),
});
type FormData = z.infer<typeof schema>;
type SettingsSection = "general" | "members" | "sources" | "mcp-apps";
const SETTINGS_SECTIONS = new Set<SettingsSection>([
  "general",
  "members",
  "sources",
  "mcp-apps",
]);

export function ProjectSettingsTab() {
  const { projectId, settingsSection } = useParams<{
    projectId: string;
    settingsSection?: string;
  }>();
  const navigate = useNavigate();
  const location = useLocation();
  const project = useProject(projectId);
  const update = useUpdateProject(projectId!);
  const connectedSources = useConnectedSources(projectId);
  const connectedApps = useConnectedApps();
  const revokeConnectedApp = useRevokeConnectedApp();
  const [deleteOpen, setDeleteOpen] = useState(false);
  const activeSection = SETTINGS_SECTIONS.has(settingsSection as SettingsSection)
    ? (settingsSection as SettingsSection)
    : "general";

  const form = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { name: "", description: "" },
  });

  // Hydrate the form when the project loads or changes.
  useEffect(() => {
    if (project.data) {
      form.reset({
        name: project.data.name,
        description: project.data.description ?? "",
      });
    }
  }, [project.data, form]);

  useEffect(() => {
    const searchParams = new URLSearchParams(location.search);
    const connectedSource = searchParams.get("connected_source");
    const connectorError = searchParams.get("connector_error");
    if (!connectedSource && !connectorError) return;
    if (connectedSource) {
      toast.success("Connected source added");
    }
    if (connectorError) {
      toast.error("Connector setup failed", { description: connectorError });
    }
    navigate(`/projects/${projectId}/settings/sources`, { replace: true });
  }, [location.search, navigate, projectId]);

  useEffect(() => {
    if (settingsSection && !SETTINGS_SECTIONS.has(settingsSection as SettingsSection)) {
      navigate(`/projects/${projectId}/settings/general`, { replace: true });
    }
  }, [navigate, projectId, settingsSection]);

  const isOwner = project.data?.your_role === "owner";
  const projectApps = (connectedApps.data ?? []).filter(
    (app) => app.project_id === project.data?.id,
  );

  const onSubmit = (data: FormData) =>
    update.mutate(
      { name: data.name, description: data.description || undefined },
      {
        onSuccess: () => toast.success("Project updated"),
        onError: (err) => toast.error("Update failed", { description: err.message }),
      },
    );

  if (!project.data) {
    return null; // ProjectLayout shows the loading/error state
  }

  return (
    <PageContainer>
      <div className="max-w-5xl space-y-4">
        <PageHeader
          title="Settings"
          description="Project details, members, data sources, and connected apps."
        />
        <div className="grid gap-6 md:grid-cols-[12rem_1fr]">
          <nav className="flex flex-wrap gap-1 md:flex-col" aria-label="Settings sections">
            <SettingsNavButton
              active={activeSection === "general"}
              onClick={() => navigate(`/projects/${projectId}/settings/general`)}

              label="General"
            />
            <SettingsNavButton
              active={activeSection === "members"}
              onClick={() => navigate(`/projects/${projectId}/settings/members`)}
              label="Members"
            />
            <SettingsNavButton
              active={activeSection === "sources"}
              onClick={() => navigate(`/projects/${projectId}/settings/sources`)}

              label="Sources"
            />
            <SettingsNavButton
              active={activeSection === "mcp-apps"}
              onClick={() => navigate(`/projects/${projectId}/settings/mcp-apps`)}

              label="MCP Apps"
            />
          </nav>
          <div className="min-w-0 space-y-6">
            {activeSection === "members" && <ProjectMembersSection />}
            {activeSection === "general" && (
              <>
                <Card className="p-6">
                  <h2 className="text-base font-semibold">General</h2>
                  <p className="mt-0.5 text-xs text-muted-foreground">
                    Basic project information visible to all members.
                  </p>
                  <form onSubmit={form.handleSubmit(onSubmit)} className="mt-4 space-y-4">
                    <FieldRow
                      id="settings-name"
                      label="Name"
                      disabled={!isOwner}
                      {...form.register("name")}
                      error={form.formState.errors.name?.message}
                    />
                    <FieldRow
                      id="settings-slug"
                      label="Slug"
                      value={project.data.slug}
                      disabled
                      readOnly
                    />
                    <div className="space-y-1.5">
                      <Label htmlFor="settings-description">Description</Label>
                      <Textarea
                        id="settings-description"
                        rows={3}
                        disabled={!isOwner}
                        {...form.register("description")}
                      />
                      {form.formState.errors.description && (
                        <p className="text-xs text-destructive">
                          {form.formState.errors.description.message}
                        </p>
                      )}
                    </div>

                    {isOwner && (
                      <div className="flex justify-end">
                        <Button
                          type="submit"
                          size="sm"
                          disabled={update.isPending || !form.formState.isDirty}
                        >
                          {update.isPending ? "Saving…" : "Save changes"}
                        </Button>
                      </div>
                    )}
                  </form>
                </Card>

                {isOwner && (
                  <Card className="border-destructive/50 p-6">
                    <h2 className="text-base font-semibold text-destructive">Danger zone</h2>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      Deleting a project removes all its files, attachments, and chunks.
                      This cannot be undone.
                    </p>
                    <div className="mt-4">
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={() => setDeleteOpen(true)}
                      >
                        Delete this project
                      </Button>
                    </div>
                    <DeleteProjectDialog
                      project={project.data}
                      open={deleteOpen}
                      onOpenChange={setDeleteOpen}
                      onDeleted={() => navigate("/projects", { replace: true })}
                    />
                  </Card>
                )}

                {!isOwner && (
                  <p className="text-xs text-muted-foreground">
                    Only project owners can edit settings or delete the project.
                  </p>
                )}
              </>
            )}

            {activeSection === "sources" && (
              <ConnectedSourcesCard
                projectId={projectId!}
                sources={connectedSources.data ?? []}
                isLoading={connectedSources.isLoading}
                isError={connectedSources.isError}
                errorMessage={connectedSources.error?.message}
              />
            )}

            {activeSection === "mcp-apps" && (
              <ConnectedAppsCard
                apps={projectApps}
                isLoading={connectedApps.isLoading}
                isError={connectedApps.isError}
                errorMessage={connectedApps.error?.message}
                revokingClientId={revokeConnectedApp.variables?.clientId}
                isRevoking={revokeConnectedApp.isPending}
                onRevoke={(app) =>
                  revokeConnectedApp.mutateAsync(
                    { clientId: app.client_id, projectId: app.project_id },
                    {
                      onSuccess: () => toast.success("App access revoked"),
                      onError: (err) =>
                        toast.error("Could not revoke access", { description: err.message }),
                    },
                  )
                }
              />
            )}
          </div>
        </div>
      </div>
    </PageContainer>
  );
}

function SettingsNavButton({
  active,
  label,
  onClick,
}: {
  active: boolean;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? "page" : undefined}
      className={[
        "flex h-9 items-center gap-2 rounded-md px-3 text-sm font-medium transition-colors",
        active
          ? "bg-accent text-accent-foreground"
          : "text-muted-foreground hover:bg-accent/50 hover:text-foreground",
      ].join(" ")}
    >
      <span>{label}</span>
    </button>
  );
}

type FieldRowProps = React.InputHTMLAttributes<HTMLInputElement> & {
  id: string;
  label: string;
  error?: string;
};
const FieldRow = forwardRef<HTMLInputElement, FieldRowProps>(
  ({ id, label, error, ...input }, ref) => (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} {...input} ref={ref} aria-invalid={!!error} />
      {error && <p className="text-xs text-destructive">{error}</p>}
    </div>
  ),
);
FieldRow.displayName = "FieldRow";

function ConnectedSourcesCard({
  projectId,
  sources,
  isLoading,
  isError,
  errorMessage,
}: {
  projectId: string;
  sources: ConnectedSource[];
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
}) {
  const [isConnectingGoogleDrive, setIsConnectingGoogleDrive] = useState(false);
  const pickerConfig = useGoogleDrivePickerConfig(projectId);
  const exchangeGoogleDriveCode = useExchangeGoogleDriveCode(projectId);
  const createGoogleDriveSources = useCreateGoogleDriveSources(projectId);
  const syncSource = useSyncConnectedSource(projectId);
  const disconnectSource = useDisconnectConnectedSource(projectId);
  const [disconnectTarget, setDisconnectTarget] = useState<ConnectedSource | null>(null);

  const connect = async () => {
    setIsConnectingGoogleDrive(true);
    try {
      const configResult = await pickerConfig.refetch();
      if (!configResult.data) {
        throw configResult.error ?? new Error("Google Drive Picker is not configured");
      }
      await loadGooglePickerLibraries();
      const code = await requestGoogleDriveCode(configResult.data);
      const credentials = await exchangeGoogleDriveCode.mutateAsync({ code });
      const folders = await pickGoogleDriveFolders({
        accessToken: credentials.access_token,
        apiKey: configResult.data.api_key,
        appId: configResult.data.app_id,
      });
      if (folders.length === 0) return;
      await createGoogleDriveSources.mutateAsync({
        credential_token: credentials.credential_token,
        folders,
      });
      toast.success(
        folders.length === 1
          ? "Google Drive folder connected"
          : "Google Drive folders connected",
        {
          description:
            "Sync is queued. Files will appear in Data after syncing finishes.",
        },
      );
    } catch (err) {
      if (err instanceof Error && err.message === "picker_cancelled") return;
      const description =
        err && typeof err === "object" && "detail" in err && typeof err.detail === "function"
          ? err.detail()
          : err instanceof Error
            ? err.message
            : "Unknown error";
      toast.error("Could not connect Google Drive", { description });
    } finally {
      setIsConnectingGoogleDrive(false);
    }
  };

  return (
    <section className="space-y-4" aria-labelledby="sources-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="sources-heading" className="text-base font-semibold">Sources</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            External folders synced into this project.
          </p>
        </div>
        <Button
          type="button"
          size="sm"
          disabled={isConnectingGoogleDrive}
          onClick={connect}
        >
          {isConnectingGoogleDrive ? "Connecting…" : "Connect Google Drive"}
        </Button>
      </div>
      <Card className="overflow-hidden p-0">
        {isLoading ? (
          <div className="h-24 animate-pulse bg-muted/20" />
        ) : isError ? (
          <p className="p-4 text-sm text-destructive">
            Failed to load connected sources: {errorMessage ?? "unknown error"}
          </p>
        ) : sources.length === 0 ? (
          <div className="space-y-1 p-6">
            <p className="text-sm font-medium">No connected sources</p>
            <p className="text-xs text-muted-foreground">
              Connect Google Drive folders to make their files available in project chat.
            </p>
          </div>
        ) : (
          sources.map((source) => (
            <div
              key={source.id}
              className="flex flex-col gap-3 border-b p-4 last:border-b-0 lg:flex-row lg:items-center lg:justify-between"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="truncate text-sm font-medium">
                    {source.display_name}
                  </p>
                  <SourceStatusBadge status={source.status} />
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Google Drive
                  {source.last_sync_at
                    ? ` · Last synced ${formatRelative(source.last_sync_at)}`
                    : " · No successful sync yet"}
                </p>
                {source.last_error && (
                  <p className="mt-1 line-clamp-2 text-xs text-destructive">
                    {source.last_error}
                  </p>
                )}
              </div>
              <div className="flex shrink-0 flex-wrap items-center gap-2">
                <Button asChild variant="ghost" size="sm">
                  <Link to={`/projects/${projectId}/files/c/${source.id}`}>View files</Link>
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={source.status === "syncing" || (syncSource.isPending && syncSource.variables === source.id)}
                  onClick={() =>
                    syncSource.mutate(source.id, {
                      onSuccess: () =>
                        toast.success("Sync queued", {
                          description:
                            "Files and folders will update when syncing finishes.",
                        }),
                      onError: (err) =>
                        toast.error("Could not queue sync", {
                          description: err.detail(),
                        }),
                    })
                  }
                >
                  {source.status === "syncing" || (syncSource.isPending && syncSource.variables === source.id)
                    ? "Syncing…" : "Sync now"}
                </Button>
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button type="button" variant="ghost" size="icon"
                      className="h-8 w-8" aria-label={`Actions for ${source.display_name}`}>
                      <MoreVertical className="size-4" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end">
                    <DropdownMenuItem destructive disabled={disconnectSource.isPending}
                      onSelect={() => setDisconnectTarget(source)}>
                      Disconnect
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
          ))
        )}
      </Card>
      <DisconnectConnectedSourceDialog
        source={disconnectTarget}
        open={!!disconnectTarget}
        isPending={disconnectSource.isPending}
        onOpenChange={(open) => {
          if (!open && !disconnectSource.isPending) setDisconnectTarget(null);
        }}
        onConfirm={() => {
          if (!disconnectTarget) return;
          disconnectSource.mutate(disconnectTarget.id, {
            onSuccess: () => {
              toast.success("Connected source removed", {
                description: "Synced files were archived from active retrieval.",
              });
              setDisconnectTarget(null);
            },
            onError: (err) =>
              toast.error("Could not remove source", {
                description: err.detail(),
              }),
          });
        }}
      />
    </section>
  );
}

function DisconnectConnectedSourceDialog({
  source,
  open,
  isPending,
  onOpenChange,
  onConfirm,
}: {
  source: ConnectedSource | null;
  open: boolean;
  isPending: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!isPending) onOpenChange(nextOpen);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Disconnect Google Drive source?</DialogTitle>
          <DialogDescription>
            This will disconnect{" "}
            <span className="font-semibold text-foreground">
              "{source?.display_name}"
            </span>{" "}
            and archive its synced files from active search, chat, and MCP
            retrieval. The original Google Drive folder is not changed.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            disabled={isPending}
            onClick={() => onOpenChange(false)}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={isPending}
            onClick={onConfirm}
          >
            {isPending ? "Disconnecting..." : "Disconnect source"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function SourceStatusBadge({ status }: { status: string }) {
  if (status === "active") return <Badge variant="success">Active</Badge>;
  if (status === "syncing") return <Badge variant="secondary">Syncing</Badge>;
  if (status === "error") return <Badge variant="destructive">Error</Badge>;
  return <Badge variant="outline">{status}</Badge>;
}

function ConnectedAppsCard({
  apps,
  isLoading,
  isError,
  errorMessage,
  isRevoking,
  revokingClientId,
  onRevoke,
}: {
  apps: OAuthConnectedApp[];
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
  isRevoking: boolean;
  revokingClientId?: string;
  onRevoke: (app: OAuthConnectedApp) => Promise<unknown>;
}) {
  const [revokeTarget, setRevokeTarget] = useState<OAuthConnectedApp | null>(null);

  return (
    <section className="space-y-4" aria-labelledby="mcp-apps-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="mcp-apps-heading" className="text-base font-semibold">MCP Apps</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Let external AI tools access this project through your account.
          </p>
        </div>
        <Button asChild variant="outline" size="sm">
          <a href={`${__TRIDE_DOCS_URL__.replace(/\/$/, "")}/agents/mcp`} target="_blank" rel="noreferrer">
            Connection guide
          </a>
        </Button>
      </div>
      <Card className="overflow-hidden p-0">
        {isLoading ? (
          <div className="h-24 animate-pulse bg-muted/20" />
        ) : isError ? (
          <p className="p-4 text-sm text-destructive">
            Failed to load connected apps: {errorMessage ?? "unknown error"}
          </p>
        ) : apps.length === 0 ? (
          <div className="space-y-1 p-6">
            <p className="text-sm font-medium">No apps connected through your account</p>
            <p className="text-xs text-muted-foreground">
              Start the connection in your MCP client, then choose this project
              and approve its access in Tride.
            </p>
          </div>
        ) : (
          apps.map((app) => (
            <div
              key={`${app.client_id}:${app.project_id}`}
              className="flex flex-col gap-3 border-b p-4 last:border-b-0 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{app.client_name}</p>
                <div className="mt-1 flex flex-wrap items-center gap-1" aria-label="Permissions">
                  {app.scopes.map((scope) => (
                    <Badge key={scope} variant="secondary" className="font-normal">
                      {scope}
                    </Badge>
                  ))}
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Authorized {formatRelative(app.granted_at)}
                  {app.last_used_at ? ` · Last used ${formatRelative(app.last_used_at)}` : " · Not used yet"}
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isRevoking && revokingClientId === app.client_id}
                className="shrink-0"
                onClick={() => setRevokeTarget(app)}
              >
                Revoke access
              </Button>
            </div>
          ))
        )}
      </Card>
      <Dialog open={!!revokeTarget} onOpenChange={(open) => {
        if (!open && !isRevoking) setRevokeTarget(null);
      }}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Revoke access?</DialogTitle>
            <DialogDescription>
              This will stop {revokeTarget?.client_name} from accessing this project
              through your account. Other members' connections are not affected.
              You can reconnect from the app later.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="ghost" disabled={isRevoking}
              onClick={() => setRevokeTarget(null)}>Cancel</Button>
            <Button type="button" variant="destructive" disabled={isRevoking}
              onClick={async () => {
                if (!revokeTarget) return;
                try {
                  await onRevoke(revokeTarget);
                  setRevokeTarget(null);
                } catch {
                  // The mutation displays the error and keeps the dialog open for retry.
                }
              }}>
              {isRevoking ? "Revoking…" : "Revoke access"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}

const scriptPromises = new Map<string, Promise<void>>();

function loadScript(src: string): Promise<void> {
  const existing = scriptPromises.get(src);
  if (existing) return existing;
  const promise = new Promise<void>((resolve, reject) => {
    const current = document.querySelector<HTMLScriptElement>(`script[src="${src}"]`);
    if (current?.dataset.loaded === "true") {
      resolve();
      return;
    }
    const script = current ?? document.createElement("script");
    script.src = src;
    script.async = true;
    script.defer = true;
    script.onload = () => {
      script.dataset.loaded = "true";
      resolve();
    };
    script.onerror = () => reject(new Error(`failed to load ${src}`));
    if (!current) document.head.appendChild(script);
  });
  scriptPromises.set(src, promise);
  return promise;
}

async function loadGooglePickerLibraries(): Promise<void> {
  await Promise.all([
    loadScript("https://apis.google.com/js/api.js"),
    loadScript("https://accounts.google.com/gsi/client"),
  ]);
  await new Promise<void>((resolve, reject) => {
    if (!window.gapi) {
      reject(new Error("Google API loader is unavailable"));
      return;
    }
    window.gapi.load("picker", resolve);
  });
}

function requestGoogleDriveCode(config: {
  client_id: string;
  scope: string;
}): Promise<string> {
  return new Promise((resolve, reject) => {
    const oauth2 = window.google?.accounts?.oauth2;
    if (!oauth2) {
      reject(new Error("Google Identity Services is unavailable"));
      return;
    }
    const client = oauth2.initCodeClient({
      client_id: config.client_id,
      scope: config.scope,
      ux_mode: "popup",
      prompt: "consent",
      include_granted_scopes: true,
      callback: (response) => {
        if (response.error) {
          reject(new Error(response.error));
          return;
        }
        if (!response.code) {
          reject(new Error("Google did not return an authorization code"));
          return;
        }
        resolve(response.code);
      },
    });
    client.requestCode();
  });
}

function pickGoogleDriveFolders({
  accessToken,
  apiKey,
  appId,
}: {
  accessToken: string;
  apiKey: string;
  appId: string;
}): Promise<Array<{ id: string; name: string | null }>> {
  return new Promise((resolve, reject) => {
    const pickerApi = window.google?.picker;
    if (!pickerApi) {
      reject(new Error("Google Picker is unavailable"));
      return;
    }
    const view = new pickerApi.DocsView(pickerApi.ViewId.FOLDERS);
    view.setIncludeFolders(true);
    view.setSelectFolderEnabled(true);
    view.setMode(pickerApi.DocsViewMode.LIST);

    const picker = new pickerApi.PickerBuilder();
    picker.addView(view);
    picker.enableFeature(pickerApi.Feature.MULTISELECT_ENABLED);
    picker.enableFeature(pickerApi.Feature.NAV_HIDDEN);
    picker.setOAuthToken(accessToken);
    picker.setDeveloperKey(apiKey);
    picker.setAppId(appId);
    picker.setTitle("Select Google Drive folders");
    picker.setCallback((data) => {
      const action = data[pickerApi.Response.ACTION];
      if (action === pickerApi.Action.CANCEL) {
        reject(new Error("picker_cancelled"));
        return;
      }
      if (action !== pickerApi.Action.PICKED) return;
      const docs = data[pickerApi.Response.DOCUMENTS];
      if (!Array.isArray(docs)) {
        resolve([]);
        return;
      }
      resolve(
        docs
          .map((doc) => {
            if (!doc || typeof doc !== "object") return null;
            const id = (doc as Record<string, unknown>)[pickerApi.Document.ID];
            const name = (doc as Record<string, unknown>)[pickerApi.Document.NAME];
            if (typeof id !== "string" || !id) return null;
            return { id, name: typeof name === "string" ? name : null };
          })
          .filter((folder): folder is { id: string; name: string | null } => !!folder),
      );
    });
    picker.build().setVisible(true);
  });
}
