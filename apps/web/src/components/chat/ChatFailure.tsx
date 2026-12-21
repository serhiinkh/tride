import { Button } from "@/components/ui/button";

type Props = { onRetry: () => void; creating?: boolean };

export function ChatFailure({ onRetry, creating = false }: Props) {
  return (
    <div role="alert" className="flex items-center justify-between gap-4 rounded-lg border px-3.5 py-3">
      <p className="text-sm text-muted-foreground">
        {creating ? "Couldn't start this chat." : "Couldn't complete the answer."}
      </p>
      <Button type="button" variant="outline" size="sm" onClick={onRetry}>
        Retry
      </Button>
    </div>
  );
}
