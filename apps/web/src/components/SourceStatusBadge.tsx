import { Badge } from "@/components/ui/badge";

export function SourceStatusBadge({ status }: { status: string }) {
  if (status === "active") return <Badge variant="success">Active</Badge>;
  if (status === "syncing") return <Badge variant="secondary">Syncing</Badge>;
  if (status === "error") return <Badge variant="destructive">Error</Badge>;
  if (status === "paused") return <Badge variant="outline">Paused</Badge>;
  return <Badge variant="outline">{status}</Badge>;
}
