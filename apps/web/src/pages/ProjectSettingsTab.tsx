import { AvatarUpload } from "@/components/AvatarUpload";
import { zodResolver } from "@hookform/resolvers/zod";
import { MoreVertical } from "lucide-react";

import { forwardRef, useCallback, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { DeleteProjectDialog } from "@/components/DeleteProjectDialog";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { ProjectMembersSection } from "@/components/ProjectMembersSection";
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
import {
  GoogleDriveFolderBrowser,
  startGoogleDriveConsent,
} from "@/components/GoogleDriveFolderBrowser";
import { JiraSourcesCard } from "@/components/JiraSources";
import { GoogleDriveIcon } from "@/components/AppIcons";
import { SourceAppCard } from "@/components/SourceAppCard";
import { SourceStatusBadge } from "@/components/SourceStatusBadge";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  useConnectedSources,
  useDisconnectConnectedSource,
  useSyncConnectedSource,
} from "@/hooks/useConnectedSources";
import { useGoogleDriveStatus } from "@/hooks/useApps";
import { useJiraSources } from "@/hooks/useJira";
import { useProject, useUpdateProject } from "@/hooks/useProjects";
import type { ConnectedSource } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

const schema = z.object({
  name: z.string().min(1, "name is required").max(255),
  description: z.string().max(2000).optional(),
});
type FormData = z.infer<typeof schema>;
type SettingsSection = "general" | "members" | "sources";
const SETTINGS_SECTIONS = new Set<SettingsSection>([
  "general",
  "members",
  "sources",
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
  const onSubmit = (data: FormData) =>
    update.mutate(
      { name: data.name, description: data.description || undefined },
      {
        onSuccess: (saved) => {
          form.reset({ name: saved.name, description: saved.description ?? "" });
          toast.success("Project updated");
        },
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
          description="Project details, members, and data sources."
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

          </nav>
          <div className="min-w-0 space-y-6">
            {activeSection === "members" && <ProjectMembersSection />}
            {activeSection === "general" && (
              <>
                <section className="space-y-4" aria-labelledby="general-heading">
                  <div>
                    <h2 id="general-heading" className="text-base font-semibold">General</h2>
                    <p className="mt-0.5 text-xs text-muted-foreground">
                      Project details visible to all members.
                    </p>
                  </div>
                  <Card className="p-6">
                    <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
                      {isOwner && <AvatarUpload url={project.data.avatar_url} name={project.data.name} path={`/v1/projects/${project.data.id}/avatar`} label="Project logo" />}
                      <FieldRow
                        id="settings-name"
                        label="Name"
                        disabled={!isOwner || update.isPending}
                        {...form.register("name")}
                        error={form.formState.errors.name?.message}
                      />
                      <FieldRow
                        id="settings-slug"
                        label="Slug"
                        value={project.data.slug}
                        disabled
                        readOnly
                        aria-describedby="settings-slug-help"
                      />
                      <p id="settings-slug-help" className="text-xs text-muted-foreground">
                        Identifies this project in its URL. It is set when the project is created and cannot be changed.
                      </p>
                      <div className="space-y-1.5">
                        <Label htmlFor="settings-description">Description</Label>
                        <Textarea
                          id="settings-description"
                          rows={3}
                          disabled={!isOwner || update.isPending}
                          {...form.register("description")}
                        />
                        {form.formState.errors.description && (
                          <p className="text-xs text-destructive">
                            {form.formState.errors.description.message}
                          </p>
                        )}
                      </div>

                      {isOwner && (
                        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
                          <p role="status" className="text-xs text-muted-foreground">
                            {update.isPending ? "Saving changes…" : form.formState.isDirty
                              ? "Unsaved changes" : update.isSuccess ? "Changes saved" : "All changes saved"}
                          </p>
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
                </section>

                {isOwner && (
                  <section className="flex flex-wrap items-start justify-between gap-4 border-t pt-6" aria-labelledby="delete-project-heading">
                    <div className="min-w-0 flex-1">
                      <h2 id="delete-project-heading" className="text-sm font-medium">Delete project</h2>
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        Permanently removes this project and its files.
                        This cannot be undone.
                      </p>
                    </div>
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={() => setDeleteOpen(true)}
                      >
                        Delete project
                      </Button>
                    <DeleteProjectDialog
                      project={project.data}
                      open={deleteOpen}
                      onOpenChange={setDeleteOpen}
                      onDeleted={() => navigate("/projects", { replace: true })}
                    />
                  </section>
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
                projectUuid={project.data?.id}
                sources={connectedSources.data ?? []}
                isLoading={connectedSources.isLoading}
                isError={connectedSources.isError}
                errorMessage={connectedSources.error?.message}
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
  projectUuid,
  sources,
  isLoading,
  isError,
  errorMessage,
}: {
  projectId: string;
  projectUuid: string | undefined;
  sources: ConnectedSource[];
  isLoading: boolean;
  isError: boolean;
  errorMessage?: string;
}) {
  const [browserOpen, setBrowserOpen] = useState(false);
  const [popupBlocked, setPopupBlocked] = useState(false);
  const [reconnectTarget, setReconnectTarget] = useState<ConnectedSource | null>(null);
  const syncSource = useSyncConnectedSource(projectId);
  const driveStatus = useGoogleDriveStatus(projectId);
  const driveIsOn = driveStatus.data?.is_on ?? false;
  const driveIsOff = driveStatus.data?.is_on === false;
  const jira = useJiraSources(projectId);
  // An app that is off is shown only while the project uses it.
  const showsJira = !!jira.data && (jira.data.is_on || jira.data.needs_account || jira.data.sources.length > 0);
  const disconnectSource = useDisconnectConnectedSource(projectId);
  const [disconnectTarget, setDisconnectTarget] = useState<ConnectedSource | null>(null);

  // The popup must open inside the click handler, before any await.
  const openBrowser = (reconnect: ConnectedSource | null) => {
    setPopupBlocked(!startGoogleDriveConsent(projectId));
    setReconnectTarget(reconnect);
    setBrowserOpen(true);
  };

  const onReconnected = useCallback(
    () =>
      toast.success("Google Drive folder reconnected", {
        description: "Sync is queued. Files and notes stay.",
      }),
    [],
  );

  const onConnected = (count: number) =>
    toast.success(
      count === 1 ? "Google Drive folder connected" : "Google Drive folders connected",
      { description: "Sync is queued. Files will appear in Context after syncing finishes." },
    );

  return (
    <section className="space-y-4" aria-labelledby="sources-heading">
      <div>
        <h2 id="sources-heading" className="text-base font-semibold">Sources</h2>
        <p className="mt-0.5 text-xs text-muted-foreground">
          What this project reads from other apps.
        </p>
      </div>
      {isError && (
        <p className="text-sm text-destructive">
          Failed to load connected sources: {errorMessage ?? "unknown error"}
        </p>
      )}
      {driveStatus.isError && (
        <p className="text-sm text-destructive">
          Failed to check Google Drive: {driveStatus.error.detail()}
        </p>
      )}
      {jira.isError && (
        <p className="text-sm text-destructive">Failed to load Jira: {jira.error.detail()}</p>
      )}
      {(isLoading || driveStatus.isLoading || jira.isLoading) && (
        <Card className="h-20 animate-pulse bg-muted/20" />
      )}
      {driveIsOff && sources.length === 0 && jira.data && !showsJira && (
        <Card className="space-y-1 p-6">
          <p className="text-sm font-medium">No app is available</p>
          <p className="text-xs text-muted-foreground">
            An administrator can turn one on under Administration, Apps.
          </p>
        </Card>
      )}
      {(driveIsOn || sources.length > 0) && (
        <SourceAppCard
          icon={<GoogleDriveIcon className="size-7 shrink-0" />}
          name="Google Drive"
          description={
            driveIsOff
              ? "Google Drive is turned off, so these folders do not sync. After 7 days only the person who connected a folder still sees its files."
              : "Bring files from your folders into this project. Everybody sees only the files they can open in Google Drive."
          }
          actions={
            driveIsOn && (
              <Button
                type="button"
                variant={sources.length > 0 ? "outline" : "default"}
                size="sm"
                onClick={() => openBrowser(null)}
              >
                {sources.length > 0 ? "Add folders" : "Connect"}
              </Button>
            )
          }
        >
          {sources.map((source) => (
            <div
              key={source.id}
              className="flex flex-col gap-3 border-b p-4 last:border-b-0 lg:flex-row lg:items-center lg:justify-between"
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="truncate text-sm font-medium">
                    {source.display_name}
                  </p>
                  <SourceStatusBadge status={driveIsOff ? "paused" : source.status} />
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  {source.last_sync_at
                    ? `Last synced ${formatRelative(source.last_sync_at)}`
                    : "No successful sync yet"}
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
                {source.can_reconnect && driveIsOn && (
                  <Button type="button" size="sm" onClick={() => openBrowser(source)}>
                    Reconnect
                  </Button>
                )}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={!driveIsOn || source.status === "paused" || source.status === "syncing" || (syncSource.isPending && syncSource.variables === source.id)}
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
                {source.can_disconnect && (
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
                )}
              </div>
            </div>
          ))}
        </SourceAppCard>
      )}
      {jira.data && showsJira && <JiraSourcesCard projectId={projectId} jira={jira.data} />}
      <GoogleDriveFolderBrowser
        projectId={projectId}
        projectUuid={projectUuid}
        open={browserOpen}
        popupBlocked={popupBlocked}
        reconnect={reconnectTarget}
        onOpenChange={setBrowserOpen}
        onConnected={onConnected}
        onReconnected={onReconnected}
      />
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
            and delete its files from this project, with their notes, suggestions and history.
            The folder in Google Drive is not changed, and you can connect it again.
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
