import { UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";

import { AddMemberDialog } from "@/components/AddMemberDialog";
import { MemberRow } from "@/components/MemberRow";
import { PageContainer } from "@/components/PageContainer";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useAuth } from "@/hooks/useAuth";
import { useMembers } from "@/hooks/useMembers";
import { useProject } from "@/hooks/useProjects";

export function ProjectMembersTab() {
  const { projectId } = useParams<{ projectId: string }>();
  const [addOpen, setAddOpen] = useState(false);
  const { user } = useAuth();
  const project = useProject(projectId);
  const members = useMembers(projectId);

  const canManage = project.data?.your_role === "owner";

  return (
    <PageContainer>
    <section className="space-y-3">
      <div className="flex items-end justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Members</h2>
          <p className="text-xs text-muted-foreground">
            People who can access this project. Owners can invite and remove
            members; members can upload files and search.
          </p>
        </div>
        {canManage && (
          <Button onClick={() => setAddOpen(true)}>
            <UserPlus className="mr-1.5 h-4 w-4" />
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
    </PageContainer>
  );
}

function EmptyMembers() {
  // Should never trigger in practice — every project has at least one owner —
  // but renders cleanly if it ever does.
  return (
    <Card className="flex flex-col items-center justify-center gap-3 p-12 text-center">
      <div className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary">
        <Users className="h-6 w-6" />
      </div>
      <p className="text-sm text-muted-foreground">No members yet.</p>
    </Card>
  );
}
