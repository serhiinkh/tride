import { zodResolver } from "@hookform/resolvers/zod";
import { Copy, Plus, Trash2 } from "lucide-react";
import { forwardRef, useEffect, useState, type FormEvent } from "react";
import { useForm } from "react-hook-form";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { z } from "zod";

import { DeleteProjectDialog } from "@/components/DeleteProjectDialog";
import { PageContainer } from "@/components/PageContainer";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  useCreateProjectToken,
  useProjectTokens,
  useRevokeProjectToken,
} from "@/hooks/useProjectTokens";
import { useProject, useUpdateProject } from "@/hooks/useProjects";
import { type ProjectToken, type ProjectTokenScope } from "@/lib/api";

const schema = z.object({
  name: z.string().min(1, "name is required").max(255),
  description: z.string().max(2000).optional(),
});
type FormData = z.infer<typeof schema>;

export function ProjectSettingsTab() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const update = useUpdateProject(projectId!);
  const [deleteOpen, setDeleteOpen] = useState(false);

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
    <div className="max-w-4xl space-y-8">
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
                disabled={update.isPending || !form.formState.isDirty}
              >
                {update.isPending ? "Saving…" : "Save changes"}
              </Button>
            </div>
          )}
        </form>
      </Card>

      {isOwner && projectId && (
        <ProjectTokensCard projectId={projectId} projectSlug={project.data.slug} />
      )}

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
    </div>
    </PageContainer>
  );
}

const DEFAULT_SCOPES: ProjectTokenScope[] = ["search:read", "files:read"];

function ProjectTokensCard({
  projectId,
  projectSlug,
}: {
  projectId: string;
  projectSlug: string;
}) {
  const tokens = useProjectTokens(projectId);
  const createToken = useCreateProjectToken(projectId);
  const revokeToken = useRevokeProjectToken(projectId);
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<ProjectTokenScope[]>(DEFAULT_SCOPES);
  const [expiresOn, setExpiresOn] = useState("");
  const [createdToken, setCreatedToken] = useState<string | null>(null);

  const toggleScope = (scope: ProjectTokenScope) => {
    setScopes((current) =>
      current.includes(scope)
        ? current.filter((item) => item !== scope)
        : [...current, scope],
    );
  };

  const onCreate = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!name.trim()) {
      toast.error("Token name is required");
      return;
    }
    if (scopes.length === 0) {
      toast.error("Choose at least one scope");
      return;
    }
    createToken.mutate(
      {
        name: name.trim(),
        scopes,
        expires_at: expiresOn ? new Date(`${expiresOn}T23:59:59.999Z`).toISOString() : null,
      },
      {
        onSuccess: (token) => {
          setCreatedToken(token.token);
          setName("");
          setScopes(DEFAULT_SCOPES);
          setExpiresOn("");
          toast.success("Token created");
        },
        onError: (err) => toast.error("Token creation failed", { description: err.message }),
      },
    );
  };

  const copyToken = async () => {
    if (!createdToken) return;
    try {
      await navigator.clipboard.writeText(createdToken);
      toast.success("Token copied");
    } catch {
      toast.error("Copy failed");
    }
  };

  return (
    <Card className="p-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="text-base font-semibold">Project tokens</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Read-only service credentials for MCP and API clients.
          </p>
          <p className="mt-2 font-mono text-xs text-muted-foreground">
            Project ref: {projectSlug}
          </p>
        </div>
      </div>

      {createdToken && (
        <div className="mt-4 rounded-md border border-success/40 bg-success/10 p-3">
          <p className="text-xs font-medium text-foreground">
            Copy this token now. It cannot be shown again.
          </p>
          <div className="mt-2 flex min-w-0 items-center gap-2">
            <code className="min-w-0 flex-1 overflow-x-auto rounded border bg-background px-2 py-1.5 text-xs">
              {createdToken}
            </code>
            <Button type="button" size="icon" variant="outline" onClick={copyToken}>
              <Copy className="h-4 w-4" />
              <span className="sr-only">Copy token</span>
            </Button>
          </div>
        </div>
      )}

      <form onSubmit={onCreate} className="mt-5 grid gap-4 md:grid-cols-[1fr_auto]">
        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="token-name">Name</Label>
            <Input
              id="token-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="MCP server"
              maxLength={255}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="token-expiry">Expiry</Label>
            <Input
              id="token-expiry"
              type="date"
              value={expiresOn}
              onChange={(event) => setExpiresOn(event.target.value)}
            />
          </div>
          <div className="space-y-2 md:col-span-2">
            <Label>Scopes</Label>
            <div className="flex flex-wrap gap-3 text-sm">
              <ScopeCheckbox
                scope="search:read"
                checked={scopes.includes("search:read")}
                onChange={() => toggleScope("search:read")}
              />
              <ScopeCheckbox
                scope="files:read"
                checked={scopes.includes("files:read")}
                onChange={() => toggleScope("files:read")}
              />
            </div>
          </div>
        </div>
        <div className="flex items-end">
          <Button type="submit" disabled={createToken.isPending} className="w-full md:w-auto">
            <Plus className="h-4 w-4" />
            {createToken.isPending ? "Creating…" : "Create token"}
          </Button>
        </div>
      </form>

      <div className="mt-6 overflow-hidden rounded-md border">
        {tokens.isLoading ? (
          <div className="h-24 animate-pulse bg-muted/20" />
        ) : tokens.isError ? (
          <p className="p-4 text-sm text-destructive">
            Failed to load tokens: {tokens.error?.message}
          </p>
        ) : !tokens.data || tokens.data.length === 0 ? (
          <p className="p-4 text-sm text-muted-foreground">No project tokens.</p>
        ) : (
          tokens.data.map((token) => (
            <TokenRow
              key={token.id}
              token={token}
              onRevoke={() =>
                revokeToken.mutate(token.id, {
                  onSuccess: () => toast.success("Token revoked"),
                  onError: (err) =>
                    toast.error("Revoke failed", { description: err.message }),
                })
              }
              revoking={revokeToken.isPending}
            />
          ))
        )}
      </div>
    </Card>
  );
}

function ScopeCheckbox({
  scope,
  checked,
  onChange,
}: {
  scope: ProjectTokenScope;
  checked: boolean;
  onChange: () => void;
}) {
  return (
    <label className="flex items-center gap-2 rounded-md border px-3 py-2">
      <input type="checkbox" checked={checked} onChange={onChange} className="h-4 w-4" />
      <span>{scope}</span>
    </label>
  );
}

function TokenRow({
  token,
  onRevoke,
  revoking,
}: {
  token: ProjectToken;
  onRevoke: () => void;
  revoking: boolean;
}) {
  const revoked = token.revoked_at !== null;
  return (
    <div className="grid gap-3 border-t p-4 first:border-t-0 md:grid-cols-[1fr_auto] md:items-center">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <p className="truncate text-sm font-medium">{token.name}</p>
          {revoked && (
            <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-xs text-destructive">
              Revoked
            </span>
          )}
        </div>
        <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
          <span>{token.token_prefix}…</span>
          <span>Created {formatDate(token.created_at)}</span>
          <span>Expires {token.expires_at ? formatDate(token.expires_at) : "never"}</span>
          <span>Last used {token.last_used_at ? formatDate(token.last_used_at) : "never"}</span>
        </div>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {token.scopes.map((scope) => (
            <span key={scope} className="rounded-full bg-secondary px-2 py-0.5 text-xs">
              {scope}
            </span>
          ))}
        </div>
      </div>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={onRevoke}
        disabled={revoked || revoking}
      >
        <Trash2 className="h-4 w-4" />
        Revoke
      </Button>
    </div>
  );
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  }).format(new Date(value));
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
