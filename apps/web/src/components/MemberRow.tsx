import { MailPlus, MoreVertical, UserMinus } from "lucide-react";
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
};

export function MemberRow({ projectId, member, currentUserId, canRemove }: Props) {
  const remove = useRemoveMember(projectId);
  const resend = useResendInvite(projectId);
  const [inviteUrl, setInviteUrl] = useState<string | null>(null);
  const isYou = member.user_id === currentUserId;
  const initial = (member.name || member.email).charAt(0).toUpperCase();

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
  const showMenu = canRemove && (!isYou || member.is_pending);

  return (
    <div className="flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0">
      <div className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full bg-primary/10 font-medium text-primary">
        {initial}
      </div>

      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 truncate text-sm font-medium">
          {member.name || member.email}
          {isYou && (
            <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
              you
            </span>
          )}
        </div>
        <div className="mt-0.5 flex items-center gap-2 text-xs text-muted-foreground">
          <span className="truncate">{member.email}</span>
          <span aria-hidden="true">·</span>
          <span>
            {member.is_pending ? "Invited" : "Joined"}{" "}
            {formatRelative(member.added_at)}
          </span>
        </div>
      </div>

      {member.is_pending ? (
        <Badge
          variant="outline"
          className="flex-shrink-0 border-amber-500/40 text-amber-500"
        >
          pending
        </Badge>
      ) : (
        <Badge
          variant={member.role === "owner" ? "default" : "outline"}
          className="flex-shrink-0"
        >
          {member.role}
        </Badge>
      )}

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
            {member.is_pending && (
              <DropdownMenuItem
                onSelect={onResend}
                disabled={resend.isPending}
                className="gap-2"
              >
                <MailPlus className="h-4 w-4" />
                Resend invite link
              </DropdownMenuItem>
            )}
            {member.is_pending && !isYou && <DropdownMenuSeparator />}
            {!isYou && (
              <DropdownMenuItem
                onSelect={onRemove}
                className="gap-2 text-destructive focus:text-destructive"
              >
                <UserMinus className="h-4 w-4" />
                Remove from project
              </DropdownMenuItem>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
