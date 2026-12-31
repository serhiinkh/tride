import { CheckCircle2, Cloud, Loader2, XCircle } from "lucide-react";

export function ConnectedSourceStatusIcon({ status }: { status: string }) {
  if (status === "active") {
    return (
      <span title="Active" aria-label="Active" className="inline-flex shrink-0">
        <CheckCircle2 className="size-4 text-emerald-500" />
      </span>
    );
  }
  if (status === "syncing") {
    return (
      <span title="Syncing" aria-label="Syncing" className="inline-flex shrink-0">
        <Loader2 className="size-4 animate-spin text-amber-500" />
      </span>
    );
  }
  if (status === "error") {
    return (
      <span title="Error" aria-label="Error" className="inline-flex shrink-0">
        <XCircle className="size-4 text-destructive" />
      </span>
    );
  }
  return (
    <span title={status} aria-label={status} className="inline-flex shrink-0">
      <Cloud className="size-4 text-muted-foreground" />
    </span>
  );
}
