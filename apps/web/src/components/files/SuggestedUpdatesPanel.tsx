import { ChevronLeft, ChevronRight, Loader2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { DecidedSuggestions } from "@/components/files/DecidedSuggestions";
import { ReasonDialog } from "@/components/files/ReasonDialog";
import { SuggestedUpdateDiff } from "@/components/files/SuggestedUpdateDiff";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAskInNewChat } from "@/hooks/useAskInNewChat";
import { useChanges } from "@/hooks/useChanges";
import {
  useApplySuggestedUpdate,
  useConflictingIds,
  useSetSuggestedUpdateStatus,
  useSuggestedUpdatePreview,
  useSuggestedUpdates,
} from "@/hooks/useSuggestedUpdates";
import type { ProjectFile, SuggestedUpdate } from "@/lib/api";
import { googleDriveUrl, readOnlyMessage } from "@/lib/fileEditing";
import { chatQuestion, groupByFile, neighbourId, type SuggestionGroup } from "@/lib/suggestionGroups";
import { cn, formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  files: ProjectFile[];
  /** From the address. Without one, the first open suggestion is shown. */
  selectedId: string | null;
  onSelect: (id: string | null) => void;
};

export function SuggestedUpdatesPanel({ projectId, files, selectedId, onSelect }: Props) {
  const suggestedUpdates = useSuggestedUpdates(projectId, "open");
  const decided = useChanges(projectId, { decisionsOnly: true });
  const apply = useApplySuggestedUpdate(projectId);
  const setStatus = useSetSuggestedUpdateStatus(projectId);
  const [listOpen, setListOpen] = useState(true);
  const [dismissing, setDismissing] = useState<SuggestedUpdate | null>(null);

  const openUpdates = suggestedUpdates.data;
  const groups = useMemo(() => groupByFile(openUpdates ?? [], files), [openUpdates, files]);
  const ordered = groups.flatMap((group) => group.items);
  const conflicts = useConflictingIds(projectId, ordered, files);
  const readOnlyIds = new Set(files.filter((file) => readOnlyMessage(file)).map(({ id }) => id));
  const labels = new Map(
    ordered.flatMap((item): [string, string][] => {
      if (conflicts.has(item.id)) return [[item.id, CONFLICT]];
      return readOnlyIds.has(item.target_file_id) ? [[item.id, READ_ONLY]] : [];
    }),
  );
  const selectedUpdate = ordered.find((item) => item.id === selectedId) ?? ordered[0] ?? null;
  const linkedIsClosed = 
    Boolean(selectedId) && selectedUpdate?.id !== selectedId && !suggestedUpdates.isFetching;
  const isBusy = apply.isPending || setStatus.isPending;

  if (suggestedUpdates.isLoading || decided.isLoading) {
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

  const applyUpdate = (item: SuggestedUpdate, overwriteSha256?: string) => {
    apply.mutate({ suggestedUpdateId: item.id, overwriteSha256 }, {
      onSuccess: () => {
        onSelect(neighbourId(ordered, item.id));
        toast.success(
          readOnlyIds.has(item.target_file_id) ? "Added as note" : "Suggested update applied",
        );
      },
      onError: (err) =>
        toast.error("Could not apply suggested update", {
          description: err.detail(),
        }),
    });
  };

  const markDone = (item: SuggestedUpdate) => {
    setStatus.mutate(
      { suggestedUpdateId: item.id, status: "resolved" },
      {
        onSuccess: () => {
          onSelect(neighbourId(ordered, item.id));
          toast.success("Marked as done");
        },
        onError: (err) =>
          toast.error("Could not update suggested update", { description: err.detail() }),
      },
    );
  };

  const dismissUpdate = (item: SuggestedUpdate, reason?: string) => {
    setStatus.mutate(
      { suggestedUpdateId: item.id, status: "dismissed", reason },
      {
        onSuccess: () => {
          setDismissing(null);
          onSelect(neighbourId(ordered, item.id));
          toast.success("Dismissed");
        },
        onError: (err) =>
          toast.error("Could not update suggested update", {
            description: err.detail(),
          }),
      },
    );
  };

  return (
    <Tabs defaultValue="open" className="flex flex-col gap-3">
      <TabsList className="self-start">
        <TabsTrigger value="open">Open</TabsTrigger>
        <TabsTrigger value="decided">Decided</TabsTrigger>
      </TabsList>
      <TabsContent value="open" className="mt-0 flex flex-col gap-3">
        {linkedIsClosed && (
          <p role="status" className="text-sm text-muted-foreground">
            This suggestion is no longer open. It was applied or dismissed, or its file was deleted.
          </p>
        )}
        {!selectedUpdate ? (
          <Empty className="border py-12">
            <EmptyHeader>
              <EmptyTitle>No open suggestions</EmptyTitle>
              <EmptyDescription>
                When an agent or a chat proposes a change to a file, you review it here.
              </EmptyDescription>
            </EmptyHeader>
          </Empty>
        ) : (
          <Card
            className={cn(
              "grid min-w-0 overflow-hidden p-0",
              listOpen
                ? "lg:grid-cols-[19rem_minmax(0,1fr)]"
                : "lg:grid-cols-[2.75rem_minmax(0,1fr)]",
            )}
          >
            <SuggestedUpdateList
              groups={groups}
              count={ordered.length}
              labels={labels}
              open={listOpen}
              onOpenChange={setListOpen}
              selectedId={selectedUpdate.id}
              onSelect={onSelect}
            />
            <SuggestedUpdateReview
              projectId={projectId}
              item={selectedUpdate}
              file={files.find((file) => file.id === selectedUpdate.target_file_id)}
              isBusy={isBusy}
              isApplying={apply.isPending && apply.variables.suggestedUpdateId === selectedUpdate.id}
              onApply={applyUpdate}
              onDone={markDone}
              onDismiss={setDismissing}
              onKeepCurrent={(item) => dismissUpdate(item)}
            />
          </Card>
        )}
      </TabsContent>
      <TabsContent value="decided" className="mt-0">
        <Card className="overflow-hidden p-0">
          <DecidedSuggestions projectId={projectId} decided={decided} />
        </Card>
      </TabsContent>
      {dismissing && (
        <ReasonDialog
          title="Dismiss this suggestion?"
          description={dismissing.title}
          confirmLabel="Dismiss"
          isPending={setStatus.isPending}
          onConfirm={(reason) => dismissUpdate(dismissing, reason)}
          onClose={() => setDismissing(null)}
        />
      )}
    </Tabs>
  );
}

function SuggestedUpdateList({
  groups,
  count,
  labels,
  open,
  onOpenChange,
  selectedId,
  onSelect,
}: {
  groups: SuggestionGroup[];
  count: number;
  /** Why a suggestion cannot simply be applied, by its id. */
  labels: Map<string, string>;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selectedId: string;
  onSelect: (id: string) => void;
}) {
  if (!open) {
    return (
      <aside className="flex min-w-0 items-center justify-between gap-2 border-b bg-muted/20 px-2 py-2 lg:flex-col lg:justify-start lg:border-b-0 lg:border-r">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Show suggestions"
          onClick={() => onOpenChange(true)}
        >
          <ChevronRight className="size-4" />
        </Button>
        <span className="text-xs font-medium text-muted-foreground lg:[writing-mode:vertical-rl]">
          {count} open
        </span>
      </aside>
    );
  }

  return (
    <aside className="min-w-0 border-b bg-muted/20 lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between gap-2 border-b px-4 py-2">
        <p className="text-xs text-muted-foreground">
          {count} open in {groups.length} {groups.length === 1 ? "file" : "files"}
        </p>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Hide suggestions"
          onClick={() => onOpenChange(false)}
        >
          <ChevronLeft className="size-4" />
        </Button>
      </div>
      <div className="scrollbar-thin flex max-h-72 flex-col gap-3 overflow-y-auto py-3 lg:max-h-[calc(100dvh-15rem)]">
        {groups.map((group) => (
          <section key={group.fileId} aria-label={group.filename}>
            <h3 className="break-words px-4 pb-1 text-xs text-muted-foreground">
              {group.folder && `${group.folder}/`}
              {group.filename}
            </h3>
            <ul>
              {group.items.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    aria-current={item.id === selectedId ? "true" : undefined}
                    title={item.title}
                    onClick={() => onSelect(item.id)}
                    className={cn(
                      "w-full border-l-2 py-1.5 pl-3.5 pr-4 text-left text-sm transition-colors",
                      item.id === selectedId
                        ? "border-primary bg-background font-medium"
                        : "border-transparent hover:bg-background/70",
                    )}
                  >
                    <span className="line-clamp-2 break-words">{item.title}</span>
                    <StateBadge label={labels.get(item.id)} className="mt-1" />
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </aside>
  );
}

const CONFLICT = "Conflict";
const READ_ONLY = "Read-only";

function StateBadge({ label, className }: { label: string | null | undefined; className?: string }) {
  if (!label) return null;
  return (
    <Badge variant={label === CONFLICT ? "warning" : "secondary"} className={className}>
      {label}
    </Badge>
  );
}

function SuggestedUpdateReview({
  projectId,
  item,
  file,
  isBusy,
  isApplying,
  onApply,
  onDone,
  onDismiss,
  onKeepCurrent,
}: {
  projectId: string;
  item: SuggestedUpdate;
  file: ProjectFile | undefined;
  isBusy: boolean;
  isApplying: boolean;
  onApply: (item: SuggestedUpdate, overwriteSha256?: string) => void;
  onDone: (item: SuggestedUpdate) => void;
  onDismiss: (item: SuggestedUpdate) => void;
  /** Settles a conflict for the file as it is. */
  onKeepCurrent: (item: SuggestedUpdate) => void;
}) {
  const readOnly = readOnlyMessage(file);
  const preview = useSuggestedUpdatePreview(projectId, item);
  const conflict = preview.data?.state === "conflict";
  const overwriteSha256 = conflict && preview.data?.after != null ? preview.data.sha256 : null;
  const driveUrl =
    file?.source_provider === "google_drive" ? googleDriveUrl(file.external_id) : null;
  const chat = useAskInNewChat(projectId);
  const canApply = Boolean(readOnly) || preview.data?.state === "ready";

  return (
    <section className="flex min-w-0 flex-col">
      <div
        className={cn(
          "flex flex-col gap-3 border-b px-4 py-3",
          // More buttons would squeeze the text beside them.
          !readOnly && !conflict && "xl:flex-row xl:items-start xl:justify-between",
        )}
      >
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="break-words text-sm font-semibold">{item.title}</h2>
            <StateBadge label={conflict ? CONFLICT : readOnly && READ_ONLY} />
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            <Link
              to={`/projects/${projectId}/files/${item.target_file_id}`}
              className="break-all font-medium text-foreground underline underline-offset-4"
            >
              {file?.filename ?? "Open file"}
            </Link>
            {" · "}
            {formatRelative(item.created_at)}
          </p>
          {item.reason && <p className="mt-2 max-w-prose break-words text-sm">{item.reason}</p>}
          {readOnly && <p className="mt-2 text-xs text-muted-foreground">{readOnly}</p>}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8"
            disabled={chat.isPending || !file || preview.isLoading}
            onClick={() => file && chat.ask(chatQuestion(item, file.filename, preview.data))}
          >
            {conflict ? "Resolve in chat" : "Discuss in chat"}
          </Button>
          {driveUrl && (
            <Button asChild variant="outline" size="sm" className="h-8">
              <a href={driveUrl} target="_blank" rel="noreferrer">
                Open in Drive
              </a>
            </Button>
          )}
          {readOnly && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8"
              disabled={isBusy}
              onClick={() => onDone(item)}
            >
              Mark as done
            </Button>
          )}
          {!conflict && (
            <Button
              type="button"
              size="sm"
              className="h-8"
              disabled={!canApply || isBusy}
              onClick={() => onApply(item)}
            >
              {isApplying && <Loader2 data-icon="inline-start" className="animate-spin" />}
              {readOnly ? "Add as note" : "Apply"}
            </Button>
          )}
          {conflict ? (
            <>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-8"
                disabled={isBusy}
                onClick={() => onKeepCurrent(item)}
              >
                Keep current text
              </Button>
              {overwriteSha256 && (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  className="h-8"
                  disabled={isBusy || preview.isFetching}
                  onClick={() => onApply(item, overwriteSha256)}
                >
                  {isApplying && <Loader2 data-icon="inline-start" className="animate-spin" />}
                  Use suggested text
                </Button>
              )}
            </>
          ) : (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8"
              disabled={isBusy}
              onClick={() => onDismiss(item)}
            >
              Dismiss
            </Button>
          )}
        </div>
      </div>
      <SuggestedUpdateDiff projectId={projectId} item={item} filename={file?.filename} />
    </section>
  );
}
