import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

type Props = {
  /** Email of the user the invite is for. Surfaced in the title so admins
   *  know which person they're sharing the link for if they have several
   *  pending invites side by side. */
  email: string;
  url: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/**
 * Modal that shows a freshly-issued activation URL the admin must share
 * out-of-band (we don't have email delivery yet). Lives until explicitly
 * dismissed — toasts auto-dismiss and admins were missing the link.
 */
export function InviteLinkDialog({ email, url, open, onOpenChange }: Props) {
  const [copied, setCopied] = useState(false);

  // Reset the "Copied" affordance whenever the dialog reopens with a new link.
  useEffect(() => {
    if (open) setCopied(false);
  }, [open, url]);

  const onCopy = () => {
    navigator.clipboard
      .writeText(url)
      .then(() => {
        setCopied(true);
        // Don't auto-close; admin may want to copy again or paste somewhere.
      })
      .catch(() =>
        toast.error("Could not copy link", { description: url }),
      );
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Activation link ready</DialogTitle>
          <DialogDescription>
            Send this link to{" "}
            <span className="font-medium text-foreground">{email}</span> so they
            can set a password and join the project. The link works once and
            expires in 7 days.
          </DialogDescription>
        </DialogHeader>

        <div className="mt-4 space-y-2">
          <div className="rounded-md border border-border bg-muted/40 px-3 py-2 font-mono text-xs break-all text-foreground select-all">
            {url}
          </div>
        </div>

        <DialogFooter className="mt-6">
          <Button
            type="button"
            variant="ghost"
            onClick={() => onOpenChange(false)}
          >
            Done
          </Button>
          <Button type="button" onClick={onCopy} className="min-w-[120px]">
            {copied ? (
              <>
                <Check className="mr-1.5 h-4 w-4" />
                Copied
              </>
            ) : (
              <>
                <Copy className="mr-1.5 h-4 w-4" />
                Copy link
              </>
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
