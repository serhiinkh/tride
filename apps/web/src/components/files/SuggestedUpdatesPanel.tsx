import { Check, CheckCheck, FileText, Loader2, X } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  useApplySuggestedUpdate,
  useSetSuggestedUpdateStatus,
  useSuggestedUpdates,
} from "@/hooks/useSuggestedUpdates";
import type { ProjectFile, SuggestedUpdate } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  files: ProjectFile[];
};

export function SuggestedUpdatesPanel({ projectId, files }: Props) {
  const suggestedUpdates = useSuggestedUpdates(projectId, "open");
  const apply = useApplySuggestedUpdate(projectId);
  const setStatus = useSetSuggestedUpdateStatus(projectId);
  const filesById = new Map(files.map((file) => [file.id, file]));
  const isBusy = apply.isPending || setStatus.isPending;

  if (suggestedUpdates.isLoading) {
    return <Card className="h-20 animate-pulse bg-muted/20" />;
  }
  if (suggestedUpdates.isError) {
    return (
      <Card className="p-4">
        <p className="text-sm text-destructive">
          Failed to load suggested updates: {suggestedUpdates.error.message}
        </p>
      </Card>
    );
  }
  const openUpdates = suggestedUpdates.data ?? [];
  if (openUpdates.length === 0) {
    return null;
  }

  const applyUpdate = (item: SuggestedUpdate) => {
    apply.mutate(item.id, {
      onSuccess: () => toast.success("Suggested update applied"),
      onError: (err) =>
        toast.error("Could not apply suggested update", {
          description: err.detail(),
        }),
    });
  };

  const closeUpdate = (item: SuggestedUpdate, status: "resolved" | "dismissed") => {
    setStatus.mutate(
      { suggestedUpdateId: item.id, status },
      {
        onSuccess: () =>
          toast.success(status === "resolved" ? "Marked resolved" : "Dismissed"),
        onError: (err) =>
          toast.error("Could not update suggested update", {
            description: err.detail(),
          }),
      },
    );
  };

  return (
    <Card className="overflow-hidden p-0">
      <div className="flex items-center justify-between gap-3 border-b px-4 py-3">
        <div>
          <h2 className="text-sm font-semibold">Suggested Updates</h2>
          <p className="text-xs text-muted-foreground">
            {openUpdates.length} open
          </p>
        </div>
        <Badge variant="secondary">{openUpdates.length}</Badge>
      </div>

      <div className="divide-y">
        {openUpdates.map((item) => {
          const file = filesById.get(item.target_file_id);
          const canApply = Boolean(item.suggested_content || item.patch);
          return (
            <article key={item.id} className="p-4">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-medium">{item.title}</h3>
                    <Badge variant="outline">Open</Badge>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <span className="inline-flex min-w-0 items-center gap-1">
                      <FileText className="size-3.5 shrink-0" />
                      <span className="truncate">
                        {file?.filename ?? item.target_file_id}
                      </span>
                    </span>
                    <span aria-hidden="true">·</span>
                    <span>{formatRelative(item.created_at)}</span>
                  </div>
                  <p className="mt-3 text-sm text-muted-foreground">{item.problem}</p>
                  {item.rationale && (
                    <p className="mt-2 text-xs text-muted-foreground">
                      {item.rationale}
                    </p>
                  )}
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  <Button
                    type="button"
                    size="sm"
                    disabled={!canApply || isBusy}
                    onClick={() => applyUpdate(item)}
                  >
                    {apply.isPending && apply.variables === item.id ? (
                      <Loader2 data-icon="inline-start" className="animate-spin" />
                    ) : (
                      <Check data-icon="inline-start" />
                    )}
                    Apply
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={isBusy}
                    onClick={() => closeUpdate(item, "resolved")}
                  >
                    <CheckCheck data-icon="inline-start" />
                    Mark resolved
                  </Button>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={isBusy}
                    onClick={() => closeUpdate(item, "dismissed")}
                  >
                    <X data-icon="inline-start" />
                    Dismiss
                  </Button>
                </div>
              </div>

              {(item.suggested_content || item.patch) && (
                <pre className="mt-3 max-h-40 overflow-auto rounded-md bg-muted/40 p-3 text-xs leading-relaxed">
                  {item.suggested_content ?? item.patch}
                </pre>
              )}
            </article>
          );
        })}
      </div>
    </Card>
  );
}
