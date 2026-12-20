import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import type { OAuthConnectedApp } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

export function ConnectedAppsSection({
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
            Manage the AI tools connected through your account across projects.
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
              Start the connection in your MCP client, then choose a project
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
                <p className="mt-0.5 truncate text-xs text-muted-foreground">Project: {app.project_name}</p>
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
              This will stop {revokeTarget?.client_name} from accessing {revokeTarget?.project_name}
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

