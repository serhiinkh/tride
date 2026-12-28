import { useState } from "react";
import { useParams } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  useApproveOAuthConsent,
  useDenyOAuthConsent,
  useOAuthConsentRequest,
} from "@/hooks/useOAuth";
import { ACCESS_TEXT, accessChoices, readScopes, type AgentAccess } from "@/lib/oauthScopes";

export function OAuthConsentPage() {
  const { requestId } = useParams<{ requestId: string }>();
  const request = useOAuthConsentRequest(requestId);
  const approve = useApproveOAuthConsent(requestId!);
  const deny = useDenyOAuthConsent(requestId!);
  const [selectedProject, setSelectedProject] = useState<string>("");
  const [selectedAccess, setSelectedAccess] = useState<AgentAccess | null>(null);

  const redirect = (url: string) => {
    window.location.assign(url);
  };

  if (!requestId) return null;

  if (request.isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background p-6">
        <Card className="w-full max-w-lg p-6">
          <p className="text-sm text-muted-foreground">Loading authorization request...</p>
        </Card>
      </div>
    );
  }

  if (request.isError || !request.data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background p-6">
        <Card className="w-full max-w-lg p-6">
          <h1 className="text-lg font-semibold">Authorization request unavailable</h1>
          <p className="mt-2 text-sm text-muted-foreground">
            This OAuth request is invalid, expired, or already completed.
          </p>
        </Card>
      </div>
    );
  }

  const data = request.data;
  // The first choice is the smallest one.
  const choices = accessChoices(data.scopes);
  const access = selectedAccess ?? choices[0];
  const scopes = access === "read" ? readScopes(data.scopes) : data.scopes;
  const canApprove = selectedProject && !approve.isPending && !deny.isPending;

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-xl p-6">
        <div className="flex items-start gap-3">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">Authorize MCP access</h1>
            <p className="mt-1 text-sm text-muted-foreground">
              {data.client.client_name} wants to use one of your Tride projects.
            </p>
          </div>
        </div>
        <div className="mt-6 flex flex-col gap-3">
          <fieldset>
            <legend className="text-xs font-medium text-muted-foreground">Access</legend>
            <div className="mt-2 flex flex-col gap-2">
              {choices.map((choice) => (
                <label
                  key={choice}
                  className="flex cursor-pointer items-center gap-3 rounded-md border p-3 text-sm"
                >
                  <input
                    type="radio"
                    name="access"
                    value={choice}
                    checked={access === choice}
                    onChange={() => setSelectedAccess(choice)}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">{ACCESS_TEXT[choice].label}</span>
                    <span className="block text-xs text-muted-foreground">
                      {ACCESS_TEXT[choice].description}
                    </span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <div>
            <p className="text-xs font-medium text-muted-foreground">Project</p>
            <div className="mt-2 flex flex-col gap-2">
              {data.projects.length === 0 ? (
                <p className="rounded-md border p-3 text-sm text-muted-foreground">
                  You are not a member of any project.
                </p>
              ) : (
                data.projects.map((project) => (
                  <label
                    key={project.id}
                    className="flex cursor-pointer items-center gap-3 rounded-md border p-3 text-sm"
                  >
                    <input
                      type="radio"
                      name="project"
                      value={project.id}
                      checked={selectedProject === project.id}
                      onChange={() => setSelectedProject(project.id)}
                    />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{project.name}</span>
                      <span className="block truncate text-xs text-muted-foreground">
                        {project.slug} · {project.role}
                      </span>
                    </span>
                  </label>
                ))
              )}
            </div>
          </div>
        </div>
        <div className="mt-6 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="outline"
            disabled={approve.isPending || deny.isPending}
            onClick={() =>
              deny.mutate(undefined, {
                onSuccess: (result) => redirect(result.redirect_url),
                onError: (err) => toast.error("Could not deny request", { description: err.message }),
              })
            }
          >
            Deny
          </Button>
          <Button
            type="button"
            disabled={!canApprove}
            onClick={() =>
              approve.mutate({ projectId: selectedProject, scopes }, {
                onSuccess: (result) => redirect(result.redirect_url),
                onError: (err) =>
                  toast.error("Could not approve request", { description: err.message }),
              })
            }
          >
            Authorize
          </Button>
        </div>
      </Card>
    </div>
  );
}
