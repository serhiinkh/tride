import { Avatar } from "@/components/Avatar";
import { MoreVertical } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { InviteLinkDialog } from "@/components/InviteLinkDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useRemoveMember, useResendInvite } from "@/hooks/useMembers";
import { ApiError, type Member } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  member: Member;
  /** Caller's user id — used to mark "you" and prevent self-remove. */
  currentUserId: string | undefined;
  /** Caller is owner; only owners see remove + resend actions. */
  canRemove: boolean;
  /** Caller is a Tride admin. Only admins can issue new invitation links. */
  canResend: boolean;
};

export function MemberRow({ projectId, member, currentUserId, canRemove, canResend }: Props) {
  const remove = useRemoveMember(projectId);
  const resend = useResendInvite(projectId);
  const [inviteUrl, setInviteUrl] = useState<string | null>(null);
  const isYou = member.user_id === currentUserId;

  const onRemove = () =>
    remove.mutate(member.user_id, {
      onSuccess: () => toast.success(`Removed ${member.email}`),
      onError: (err) => {
        if (err instanceof ApiError && err.status === 409) {
          toast.error("Can't remove the last owner of a project", {
            description: "Promote another member to owner first.",
          });
          return;
        }
        toast.error("Failed to remove member", { description: err.message });
      },
    });

  const onResend = () =>
    resend.mutate(member.user_id, {
      onSuccess: ({ activation_url }) => setInviteUrl(activation_url),
      onError: (err) =>
        toast.error("Failed to resend invite", { description: err.message }),
    });

  // Only render an actions menu if there's at least one available action.
  const showResend = canResend && member.is_pending;
  const showMenu = canRemove && (!isYou || showResend);

  const role = member.role === "owner" ? "Owner" : "Member";

  return (
    <div className="@container/member flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0">
      <Avatar url={member.avatar_url} name={member.name || member.email} className="size-9 rounded-full" />
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 items-center gap-2 text-sm font-medium">
          <span className="truncate">{member.name || member.email}</span>
          {isYou && (
            <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
              you
            </span>
          )}
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          {member.name && <span className="min-w-0 truncate">{member.email}</span>}
          <span>
            {member.is_pending ? "Invited" : "Joined"}{" "}
            {formatRelative(member.added_at)}
          </span>
          {member.is_pending && <Badge variant="secondary" className="text-xs font-normal">Pending invitation</Badge>}
          <span className="w-full @lg/member:hidden">{role}</span>
        </div>
      </div>

      <span className="hidden shrink-0 text-xs text-muted-foreground @lg/member:block">
        {role}
      </span>

      {inviteUrl && (
        <InviteLinkDialog
          email={member.email}
          url={inviteUrl}
          open={!!inviteUrl}
          onOpenChange={(o) => {
            if (!o) setInviteUrl(null);
          }}
        />
      )}

      <div className="w-8 shrink-0">
        {showMenu && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                size="icon"
                className="h-8 w-8 text-muted-foreground"
                aria-label="Member actions"
              >
                <MoreVertical className="h-4 w-4" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-52">
              {showResend && (
                <DropdownMenuItem
                  onSelect={onResend}
                  disabled={resend.isPending}
                  className="gap-2"
                >
                  Resend invite link
                </DropdownMenuItem>
              )}
              {showResend && !isYou && <DropdownMenuSeparator />}
              {!isYou && (
                <DropdownMenuItem
                  onSelect={onRemove}
                  className="gap-2 text-destructive focus:text-destructive"
                >
                  Remove from project
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    </div>
  );
}
