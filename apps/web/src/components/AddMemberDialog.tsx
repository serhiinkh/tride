import { zodResolver } from "@hookform/resolvers/zod";
import { forwardRef, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { InviteLinkDialog } from "@/components/InviteLinkDialog";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useSignInProviders } from "@/hooks/useAuth";
import { useAddMember } from "@/hooks/useMembers";
import { ApiError } from "@/lib/api";

// Always invited as `member` for now — owner promotion is a later increment.
const schema = z.object({ email: z.string().email("invalid email") });
type FormData = z.infer<typeof schema>;

type Props = {
  projectId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

export function AddMemberDialog({ projectId, open, onOpenChange }: Props) {
  const addMember = useAddMember(projectId);
  // Links exist only where people sign in with a password.
  const providers = useSignInProviders().data ?? [];
  const labels = providers.map((provider) => provider.label).join(" or ");
  const behindIap = providers.some((provider) => provider.id === "iap");
  // When the backend returns a fresh activation URL (newly-created pending
  // user), we hand off to a sticky modal instead of a toast — admins were
  // missing the link when it auto-dismissed.
  const [inviteLink, setInviteLink] = useState<{ email: string; url: string } | null>(null);

  const form = useForm<FormData>({
    resolver: zodResolver(schema),
    defaultValues: { email: "" },
  });

  const onSubmit = (data: FormData) =>
    addMember.mutate(data, {
      onSuccess: (member) => {
        form.reset();
        onOpenChange(false);
        if (member.activation_url) {
          setInviteLink({ email: member.email, url: member.activation_url });
        } else if (member.is_pending) {
          // Invited for provider sign-in: no link to hand over.
          toast.success(`Invited ${member.email}`, {
            description: "Tride does not send an email. Send them the address of Tride.",
            duration: 10_000,
          });
        } else {
          toast.success(`Added ${member.email} to the project`);
        }
      },
      onError: (err) => {
        if (err instanceof ApiError && err.status === 409) {
          form.setError("email", { message: "already a member of this project" });
          return;
        }
        toast.error("Failed to add member", { description: err.message });
      },
    });

  return (
    <>
      {inviteLink && (
        <InviteLinkDialog
          email={inviteLink.email}
          url={inviteLink.url}
          open={!!inviteLink}
          onOpenChange={(o) => {
            if (!o) setInviteLink(null);
          }}
        />
      )}
    <Dialog
      open={open}
      onOpenChange={(o) => {
        if (!addMember.isPending) onOpenChange(o);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Invite to project</DialogTitle>
          <DialogDescription>
            {labels
              ? `They join by signing in with ${labels}, using this email. Tride does not send an email, so tell them the address.`
              : "People without a Tride account get an activation link that you can share."}
          </DialogDescription>
          {behindIap && (
            <DialogDescription>
              Their email must also be allowed to open Tride. Ask the person who set it up.
            </DialogDescription>
          )}
        </DialogHeader>

        <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
          <FieldRow
            id="member-email"
            label="Email"
            type="email"
            placeholder="teammate@example.com"
            autoComplete="off"
            autoFocus
            {...form.register("email")}
            error={form.formState.errors.email?.message}
          />

          <DialogFooter className="mt-6">
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
              disabled={addMember.isPending}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={addMember.isPending}>
              {addMember.isPending ? "Inviting…" : "Invite"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
    </>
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
