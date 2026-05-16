import { zodResolver } from "@hookform/resolvers/zod";
import { PlugZap, Settings2 } from "lucide-react";
import { forwardRef, useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { DeleteProjectDialog } from "@/components/DeleteProjectDialog";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useConnectedApps, useRevokeConnectedApp } from "@/hooks/useOAuth";
import { useProject, useUpdateProject } from "@/hooks/useProjects";
import type { OAuthConnectedApp } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

const schema = z.object({
  name: z.string().min(1, "name is required").max(255),
  description: z.string().max(2000).optional(),
});
type FormData = z.infer<typeof schema>;
type SettingsSection = "general" | "mcp-apps";

export function ProjectSettingsTab() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const update = useUpdateProject(projectId!);
  const connectedApps = useConnectedApps();
  const revokeConnectedApp = useRevokeConnectedApp();
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [activeSection, setActiveSection] = useState<SettingsSection>("general");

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
          description="Project configuration and connected MCP application access."
        />

        <div className="grid gap-6 md:grid-cols-[12rem_1fr]">
          <nav className="flex gap-1 md:flex-col" aria-label="Settings sections">
            <SettingsNavButton
              active={activeSection === "general"}
              onClick={() => setActiveSection("general")}
              icon={<Settings2 className="size-4" />}
              label="General"
            />
            <SettingsNavButton
              active={activeSection === "mcp-apps"}
              onClick={() => setActiveSection("mcp-apps")}
              icon={<PlugZap className="size-4" />}
              label="MCP Apps"
            />
          </nav>

          <div className="min-w-0 space-y-6">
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

            {activeSection === "mcp-apps" && (
              <ConnectedAppsCard
                apps={projectApps}
                isLoading={connectedApps.isLoading}
                isError={connectedApps.isError}
                errorMessage={connectedApps.error?.message}
                revokingClientId={revokeConnectedApp.variables?.clientId}
                isRevoking={revokeConnectedApp.isPending}
                onRevoke={(app) =>
                  revokeConnectedApp.mutate(
                    { clientId: app.client_id, projectId: app.project_id },
                    {
                      onSuccess: () => toast.success("Connected app revoked"),
                      onError: (err) =>
                        toast.error("Could not revoke app", { description: err.message }),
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
  icon,
  label,
  onClick,
}: {
  active: boolean;
  icon: React.ReactNode;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={[
        "flex h-9 items-center gap-2 rounded-md px-3 text-sm font-medium transition-colors",
        active
          ? "bg-accent text-accent-foreground"
          : "text-muted-foreground hover:bg-accent/50 hover:text-foreground",
      ].join(" ")}
    >
      {icon}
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
  onRevoke: (app: OAuthConnectedApp) => void;
}) {
  return (
    <Card className="p-6">
      <div className="flex items-start gap-3">
        <div className="flex size-9 items-center justify-center rounded-md border bg-muted/30">
          <PlugZap className="size-4" />
        </div>
        <div>
          <h2 className="text-base font-semibold">Connected apps</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            OAuth applications with access to this project.
          </p>
        </div>
      </div>

      <div className="mt-4 overflow-hidden rounded-md border">
        {isLoading ? (
          <div className="h-24 animate-pulse bg-muted/20" />
        ) : isError ? (
          <p className="p-4 text-sm text-destructive">
            Failed to load connected apps: {errorMessage ?? "unknown error"}
          </p>
        ) : apps.length === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">
            No connected apps for this project.
          </p>
        ) : (
          apps.map((app) => (
            <div
              key={`${app.client_id}:${app.project_id}`}
              className="flex flex-col gap-3 border-b p-4 last:border-b-0 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="truncate text-sm font-medium">{app.client_name}</p>
                  {app.scopes.map((scope) => (
                    <span
                      key={scope}
                      className="rounded-full bg-secondary px-2 py-0.5 text-xs"
                    >
                      {scope}
                    </span>
                  ))}
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Granted {formatRelative(app.granted_at)}
                  {app.last_used_at ? ` · Used ${formatRelative(app.last_used_at)}` : ""}
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={isRevoking && revokingClientId === app.client_id}
                onClick={() => onRevoke(app)}
              >
                Revoke
              </Button>
            </div>
          ))
        )}
      </div>
    </Card>
  );
}
