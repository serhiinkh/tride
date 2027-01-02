import { useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import { useCancelEmbeddings, useDeleteEmbeddings, useEmbeddings, usePrepareEmbeddings } from "@/hooks/useEmbeddings";
import type { ApiError, EmbeddingStatus } from "@/lib/api";
import { prepareCost, prepareProgress, readyCount, textCount } from "@/lib/embeddings";

type OldVectors = EmbeddingStatus["old"][number];

const failed = (title: string) => (error: ApiError) => toast.error(title, { description: error.detail() });

/** Changing the model that search uses. Hidden while there is nothing to do. */
export function EmbeddingModel() {
  const { data: status } = useEmbeddings();
  if (!status || (status.state === "current" && status.old.length === 0)) return null;
  return (
    <Card className="overflow-hidden p-0">
      <div className="border-b px-4 py-3"><h3 className="text-sm font-semibold">Search model</h3></div>
      <div className="divide-y">
        {status.state !== "current" && <Change status={status} />}
        {status.old.map((old) => <Old key={old.id} old={old} />)}
      </div>
    </Card>
  );
}

function Change({ status }: { status: EmbeddingStatus }) {
  const prepare = usePrepareEmbeddings();
  const cancel = useCancelEmbeddings();
  const start = () => prepare.mutate(undefined, { onError: failed("Could not start") });
  const isWaiting = status.state === "waiting";
  return (
    <div className="space-y-3 px-4 py-3">
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <p className="break-words text-sm font-medium">{status.model} to {status.next_model}</p>
          {status.state === "stopped" && <Badge variant="warning">Needs attention</Badge>}
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          {isWaiting
            ? `The server configuration names a new model. Search keeps using ${status.model} until your documents are prepared for the new one. Their text is sent to the new model.`
            : status.state === "preparing"
              ? `Search keeps using ${status.model} until everything is ready.`
              : "The work stopped after several tries. Check that the model answers, then try again. Nothing is lost, and search still works."}
        </p>
      </div>
      {!isWaiting && (
        <div
          role="progressbar" aria-label="Prepared texts" aria-valuemin={0} aria-valuemax={status.texts}
          aria-valuenow={status.ready} className="h-1.5 overflow-hidden rounded-full bg-muted"
        >
          <div className="h-full bg-foreground transition-[width]" style={{ width: `${(100 * status.ready) / (status.texts || 1)}%` }} />
        </div>
      )}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs tabular-nums text-muted-foreground">
          {isWaiting
            ? prepareCost(status)
            : status.state === "preparing"
              ? prepareProgress(status)
              : readyCount(status)}
        </p>
        <div className="flex gap-2">
          {!isWaiting && (
            <Button
              variant="outline" size="sm" disabled={cancel.isPending}
              onClick={() => cancel.mutate(undefined, { onError: failed("Could not cancel") })}
            >
              Cancel
            </Button>
          )}
          {status.state !== "preparing" && (
            <Button size="sm" disabled={prepare.isPending} onClick={start}>
              {isWaiting ? "Prepare documents" : "Try again"}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

function Old({ old }: { old: OldVectors }) {
  const [asks, setAsks] = useState(false);
  const remove = useDeleteEmbeddings();
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
      <div className="min-w-0">
        <p className="break-words text-sm font-medium">Old vectors of {old.model}</p>
        <p className="mt-0.5 text-xs text-muted-foreground">
          {old.deleting ? `Deleting, ${textCount(old.texts)} left` : `${textCount(old.texts)}. Search does not use them. Keep them to go back quickly.`}
        </p>
      </div>
      <Button variant="outline" size="sm" disabled={old.deleting} onClick={() => setAsks(true)}>Delete</Button>
      <Dialog open={asks} onOpenChange={setAsks}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Delete old vectors?</DialogTitle>
            <DialogDescription>
              Your documents and search stay as they are. To go back to {old.model}, Tride has to prepare all documents again.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="mt-4">
            <Button variant="ghost" onClick={() => setAsks(false)}>Cancel</Button>
            <Button
              variant="destructive" disabled={remove.isPending}
              onClick={() => remove.mutate(old.id, { onSuccess: () => setAsks(false), onError: failed("Could not delete") })}
            >
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
