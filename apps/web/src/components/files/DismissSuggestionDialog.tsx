import { Loader2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Field } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

/** Mount it only while open, so the reason starts empty. */
export function DismissSuggestionDialog({
  title,
  isPending,
  onDismiss,
  onClose,
}: {
  title: string;
  isPending: boolean;
  onDismiss: (reason?: string) => void;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-md">
        <form
          className="flex flex-col gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            onDismiss(reason.trim() || undefined);
          }}
        >
          <DialogHeader>
            <DialogTitle>Dismiss this suggestion?</DialogTitle>
            <DialogDescription>{title}</DialogDescription>
          </DialogHeader>
          <Field>
            <Label htmlFor="dismiss-reason">Reason (optional)</Label>
            <Input
              id="dismiss-reason"
              value={reason}
              maxLength={2000}
              onChange={(event) => setReason(event.target.value)}
            />
          </Field>
          <DialogFooter>
            <Button type="button" variant="ghost" disabled={isPending} onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={isPending}>
              {isPending && <Loader2 data-icon="inline-start" className="animate-spin" />}
              Dismiss
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
