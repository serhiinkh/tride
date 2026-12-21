import { useState } from "react";
import { useParams } from "react-router-dom";

import { AddMemberDialog } from "@/components/AddMemberDialog";
import { MemberRow } from "@/components/MemberRow";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAuth, useSignInProviders } from "@/hooks/useAuth";
import { useMembers } from "@/hooks/useMembers";
import { useProject } from "@/hooks/useProjects";

export function ProjectMembersSection() {
  const { projectId } = useParams<{ projectId: string }>();
  const [addOpen, setAddOpen] = useState(false);
  const { user } = useAuth();
  // Activation links are off while a provider is configured (D-041).
  const providers = useSignInProviders();
  const linksEnabled = providers.isSuccess && providers.data.length === 0;
  const project = useProject(projectId);
  const members = useMembers(projectId);

  const canManage = project.data?.your_role === "owner";

  return (
    <section className="space-y-4" aria-labelledby="members-heading">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="members-heading" className="text-base font-semibold">Members</h2>
          <p className="mt-0.5 text-xs text-muted-foreground">Manage access to this project.</p>
        </div>
        {canManage && (
          <Button size="sm" onClick={() => setAddOpen(true)}>
            Add member
          </Button>
        )}
      </div>

      {members.isLoading ? (
        <Card className="h-32 animate-pulse bg-muted/20" />
      ) : members.isError ? (
        <Card className="p-6">
          <p className="text-sm text-destructive">
            Failed to load members: {members.error?.message}
          </p>
        </Card>
      ) : !members.data || members.data.length === 0 ? (
        <EmptyMembers />
      ) : (
        <Card className="overflow-hidden p-0">
          {members.data.map((member) => (
            <MemberRow
              key={member.user_id}
              projectId={projectId!}
              member={member}
              currentUserId={user?.id}
              canRemove={canManage}
              canResend={canManage && !!user?.is_admin && linksEnabled}
            />
          ))}
        </Card>
      )}

      {projectId && (
        <AddMemberDialog
          projectId={projectId}
          open={addOpen}
          onOpenChange={setAddOpen}
        />
      )}
    </section>
  );
}

function EmptyMembers() {
  // Should never trigger in practice — every project has at least one owner —
  // but renders cleanly if it ever does.
  return (
    <Card className="flex flex-col items-center justify-center gap-3 p-12 text-center">
      <p className="text-sm text-muted-foreground">No members yet.</p>
    </Card>
  );
}
