import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CheckSquare, ChevronRight, Cloud, FileText, Folder as FolderIcon, Loader2, MoreVertical, Trash2, X, XCircle } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";

import {
  BulkDeleteDialog,
  type SelectionTarget,
} from "@/components/files/BulkDeleteDialog";
import { ArchiveFileDialog } from "@/components/files/ArchiveFileDialog";
import { ArchiveFolderDialog } from "@/components/files/ArchiveFolderDialog";
import { DeleteFolderDialog } from "@/components/files/DeleteFolderDialog";
import { DataNewMenu } from "@/components/files/DataNewMenu";
import { DropZone } from "@/components/files/DropZone";
import { FilesBreadcrumb } from "@/components/files/FilesBreadcrumb";
import { FolderRow } from "@/components/files/FolderRow";
import { MoveFileDialog } from "@/components/files/MoveFileDialog";
import { NewFolderDialog } from "@/components/files/NewFolderDialog";
import { RenameFileDialog } from "@/components/files/RenameFileDialog";
import { RenameFolderDialog } from "@/components/files/RenameFolderDialog";
import { FileBadges } from "@/components/files/FileBadges";
import { googleDriveUrl } from "@/lib/fileEditing";
import { FileNameLink } from "@/components/files/FileNameLink";
import { FileTags } from "@/components/files/FileTags";
import { FileRow } from "@/components/FileRow";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { FileProcessingFeedback } from "@/components/files/FileProcessingFeedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  useDisconnectConnectedSource,
  useConnectedSourceItems,
  useConnectedSources,
  useIgnoreConnectedSourceItem,
  useRestoreConnectedSourceItem,
  useSyncConnectedSource,
} from "@/hooks/useConnectedSources";
import { useFiles, useUpdateFileMetadata } from "@/hooks/useFiles";
import { useFilePickerUpload } from "@/hooks/useFilePickerUpload";
import { useFolders } from "@/hooks/useFolders";
import { useProject } from "@/hooks/useProjects";
import { useRowSelection } from "@/hooks/useRowSelection";
import { uploadDropped } from "@/lib/folderUpload";
import { documentKindLabel } from "@/lib/filePreview";
import { cn, formatBytes, formatRelative } from "@/lib/utils";
import {
  type ConnectedSource,
  type ConnectedSourceFileEntry,
  type ConnectedSourceItem,
  type Folder,
  type ProjectFile,
} from "@/lib/api";

// Selection keys are prefixed by kind so a folder and a file with the same
// UUID (impossible in practice, but cheap insurance) can't collide.
const folderKey = (id: string) => `folder:${id}`;
const fileKey = (id: string) => `file:${id}`;

export function ProjectFilesTab() {
  const { projectId, folderId, sourceId, connectedFolderItemId } = useParams<{
    projectId: string;
    folderId?: string;
    sourceId?: string;
    connectedFolderItemId?: string;
  }>();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const fileUpload = useFilePickerUpload(projectId, folderId);
  const folders = useFolders(projectId);
  const connectedSources = useConnectedSources(projectId);
  const connectedBrowser = useConnectedSourceItems(
    projectId,
    sourceId,
    connectedFolderItemId,
  );
  const syncConnectedSource = useSyncConnectedSource(projectId ?? "");
  const ignoreConnectedItem = useIgnoreConnectedSourceItem(projectId ?? "");
  const restoreConnectedItem = useRestoreConnectedSourceItem(projectId ?? "");
  const disconnectConnectedSource = useDisconnectConnectedSource(projectId ?? "");
  const moveFile = useUpdateFileMetadata(projectId ?? "");
  const isConnectedView = Boolean(sourceId);

  // Files scope: when a folderId is in the URL we filter to that folder; at
  // root we explicitly request "files with no folder" so the listing matches
  // what the user sees in the UI (folders + root-level files only).
  const files = useFiles(projectId, {
    folderId: folderId ?? undefined,
    rootOnly: !folderId,
  });

  // canModify: any project member can upload + manage; non-members are gated
  // upstream by the API's membership dep.
  const canModify =
    project.data?.your_role !== null && project.data?.your_role !== undefined;
  // Deleting cannot be undone, so only owners can. Selecting rows only serves
  // deleting, so other members do not get it either.
  const canDelete = project.data?.your_role === "owner";

  const currentFolder = !isConnectedView && folderId
    ? folders.data?.find((f) => f.id === folderId)
    : undefined;

  // Direct child folders of the current location (parent_folder_id matches).
  const childFolders = useMemo(() => {
    if (!folders.data) return [];
    if (isConnectedView) return [];
    return folders.data
      .filter((f) =>
        folderId ? f.parent_folder_id === folderId : f.parent_folder_id === null,
      )
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [folders.data, folderId, isConnectedView]);

  // Per-folder file count for the FolderRow meta. Recursive — counts every
  // file in the folder's subtree by matching files whose denormalized
  // folder_path starts with this folder's path. Otherwise a folder
  // containing only subfolders would misleadingly show "0 files".
  const allFiles = useFiles(projectId);
  const fileCountByFolder = useMemo(() => {
    const counts: Record<string, number> = {};
    if (!allFiles.data || !folders.data) return counts;
    for (const folder of folders.data) {
      counts[folder.id] = allFiles.data.filter((f) =>
        f.folder_path.startsWith(folder.path),
      ).length;
    }
    return counts;
  }, [allFiles.data, folders.data]);

  const subtreeFileCount = (folder: Folder) => fileCountByFolder[folder.id] ?? 0;

  // Project-wide ingestion progress. Polled implicitly via `allFiles`
  // (useFiles polls every 2s while anything is in_progress, then idles).
  // The "current" filename is the first in-progress one — approximate but
  // reflects what users see in the per-row badges, and good enough for a
  // single-worker dev setup.
  //
  // We deliberately exclude files that have been `in_progress` for longer
  // than `STUCK_THRESHOLD_MS`. A worker crash mid-job leaves the row
  // marked in_progress forever, and without this filter the banner
  // shows "Indexing 1 file" indefinitely with no way to clear it.
  // (Server-side sweeper to auto-fail those is the proper long-term fix.)
  const progress = useMemo(() => {
    const STUCK_THRESHOLD_MS = 30 * 60 * 1000;
    const now = Date.now();
    const all = allFiles.data ?? [];
    if (all.length === 0) return null;
    const inProgress = all.filter((f) => {
      if (!f.attachments.some((a) => a.status === "in_progress")) return false;
      const createdMs = new Date(f.created_at).getTime();
      return now - createdMs < STUCK_THRESHOLD_MS;
    });
    if (inProgress.length === 0) return null;
    // `done` excludes both completed AND stuck — counting completed only
    // would imply progress is being made on those stuck rows, which it
    // isn't. The number reflects "files we're actively chasing".
    return {
      inProgress: inProgress.length,
      total: all.length,
      done: all.filter((f) =>
        f.attachments.some((a) => a.status === "completed"),
      ).length,
      currentName: inProgress[0]?.filename,
    };
  }, [allFiles.data]);

  const [newFolderOpen, setNewFolderOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<Folder | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Folder | null>(null);
  const [archiveFolderTarget, setArchiveFolderTarget] = useState<Folder | null>(null);
  const [bulkDeleteOpen, setBulkDeleteOpen] = useState(false);
  const openFile = (file: ProjectFile) =>
    navigate(`/projects/${projectId}/files/${file.id}`);
  const [renameFileTarget, setRenameFileTarget] = useState<ProjectFile | null>(null);
  const [moveFileTarget, setMoveFileTarget] = useState<ProjectFile | null>(null);
  const [archiveFileTarget, setArchiveFileTarget] = useState<ProjectFile | null>(null);
  const [disconnectSourceTarget, setDisconnectSourceTarget] =
    useState<ConnectedSource | null>(null);

  const directFiles = useMemo(
    () =>
      isConnectedView
        ? []
        : (files.data ?? []).filter((file) => file.source_type === "direct_upload"),
    [files.data, isConnectedView],
  );
  const connectedRootSources =
    !isConnectedView && !folderId ? (connectedSources.data ?? []).filter((source) => source.in_files !== false) : [];
  const connectedFolders = connectedBrowser.data?.folders ?? [];
  const connectedFileEntries = connectedBrowser.data?.file_entries ?? [];

  // Ordered key list — folders first (sort alpha), then files in API order.
  // Drives shift-click range selection, so the order must match what the
  // user sees on screen.
  const orderedKeys = useMemo(
    () => [
      ...childFolders.map((f) => folderKey(f.id)),
      ...directFiles.map((f) => fileKey(f.id)),
    ],
    [childFolders, directFiles],
  );
  const sel = useRowSelection(orderedKeys);
  // Reset selection when navigating between folders so it doesn't carry
  // across views (the visible rows change entirely).
  useEffect(() => {
    sel.clear();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: only respond to route scope changes
  }, [folderId, sourceId, connectedFolderItemId]);

  // Cmd/Ctrl+A selects everything visible. Document-level listener since
  // the list rows aren't focusable as a single unit.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const meta = e.metaKey || e.ctrlKey;
      if (!canDelete || !meta || e.key !== "a") return;
      // Ignore when the user is typing in an input/textarea/contenteditable.
      const target = e.target as HTMLElement | null;
      if (
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.isContentEditable
      ) {
        return;
      }
      if (orderedKeys.length === 0) return;
      e.preventDefault();
      sel.selectAll(orderedKeys);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [canDelete, orderedKeys, sel]);

  // Resolve selection keys to {kind, id, name} for the dialog + post-delete
  // toast. Only includes entries that are visible in the current folder.
  const selectionTargets: SelectionTarget[] = useMemo(() => {
    const out: SelectionTarget[] = [];
    for (const f of childFolders) {
      if (sel.isSelected(folderKey(f.id))) {
        out.push({ kind: "folder", id: f.id, name: f.name });
      }
    }
    for (const f of directFiles) {
      if (sel.isSelected(fileKey(f.id))) {
        out.push({ kind: "file", id: f.id, name: f.filename });
      }
    }
    return out;
  }, [sel, childFolders, directFiles]);

  const onDrop = (data: DataTransfer) => {
    if (!canModify || isConnectedView) return;
    void uploadDropped(data, projectId!, folderId ?? null, qc).catch((err) => {
      toast.error("Upload failed", {
        description: err instanceof Error ? err.message : String(err),
      });
    });
  };

  const moveDirectFileToFolder = (fileId: string, targetFolder: Folder) => {
    if (!projectId) return;
    const file = directFiles.find((item) => item.id === fileId);
    if (!file || file.folder_id === targetFolder.id) return;

    moveFile.mutate(
      { fileId, input: { folder_id: targetFolder.id } },
      {
        onSuccess: () => {
          sel.clear();
          toast.success(`Moved "${file.filename}"`);
        },
        onError: (err) => {
          toast.error("Move failed", {
            description: err instanceof Error ? err.message : String(err),
          });
        },
      },
    );
  };

  const ignoreConnectedSourceItem = (item: ConnectedSourceItem) => {
    if (!sourceId) return;
    ignoreConnectedItem.mutate(
      { sourceId, itemId: item.id },
      {
        onSuccess: () =>
          toast.success(
            item.item_type === "folder" ? "Folder ignored" : "File ignored",
            {
              description:
                "It was archived from active retrieval and will be skipped on sync.",
            },
          ),
        onError: (err) =>
          toast.error("Could not ignore item", {
            description: err.detail(),
          }),
      },
    );
  };

  const restoreConnectedSourceItem = (item: ConnectedSourceItem) => {
    if (!sourceId) return;
    restoreConnectedItem.mutate(
      { sourceId, itemId: item.id },
      {
        onSuccess: () =>
          toast.success(
            item.item_type === "folder" ? "Folder restored" : "File restored",
            {
              description: "It will be included again on future syncs.",
            },
          ),
        onError: (err) =>
          toast.error("Could not restore item", {
            description: err.detail(),
          }),
      },
    );
  };

  const isLoading =
    isConnectedView
      ? connectedBrowser.isLoading
      : folders.isLoading || files.isLoading || connectedSources.isLoading;
  const isError =
    isConnectedView
      ? connectedBrowser.isError
      : folders.isError || files.isError || connectedSources.isError;
  const error =
    isConnectedView
      ? connectedBrowser.error
      : folders.error ?? files.error ?? connectedSources.error;
  const hasContent = isConnectedView
    ? connectedFolders.length > 0 || connectedFileEntries.length > 0
    : childFolders.length > 0 ||
      directFiles.length > 0 ||
      connectedRootSources.length > 0;
  const allSelected = sel.count > 0 && sel.count === orderedKeys.length;

  return (
    <PageContainer>
      <input
        ref={fileUpload.inputRef}
        type="file"
        multiple
        className="hidden"
        onChange={fileUpload.onChange}
        disabled={fileUpload.busy || !canModify || isConnectedView}
      />
      <DropZone onDrop={onDrop} disabled={!canModify || isConnectedView}>
        <section className="flex flex-col gap-3">
          <PageHeader
            title="Context"
            description="The files and folders your team and agents work from."
            actions={
              canModify && projectId && !isConnectedView && (
                <DataNewMenu
                  projectId={projectId}
                  folderId={folderId}
                  onNewFolder={() => setNewFolderOpen(true)}
                  onCreatedTextFile={openFile}
                  onUploadFiles={fileUpload.open}
                  uploadingFiles={fileUpload.busy}
                />
              )
            }
          />

          {/* Selection toolbar keeps the same height in both states so the
              list below doesn't jump. */}
          <div className="flex min-h-9 items-center justify-between gap-2">
            {sel.count > 0 ? (
              <div className="flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={sel.clear}
                  className="gap-1.5"
                >
                  <X className="size-3.5" />
                  Clear
                </Button>
                <span className="text-sm font-medium">
                  {sel.count} selected
                </span>
                {!allSelected && hasContent && (
                  <Button
                    variant="ghost"
                    size="icon"
                    onClick={() => sel.selectAll(orderedKeys)}
                    className="size-8 text-muted-foreground"
                    aria-label="Select all"
                    title="Select all"
                  >
                    <CheckSquare className="size-4" />
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="icon"
                  onClick={() => setBulkDeleteOpen(true)}
                  className="size-8 text-destructive hover:bg-destructive/10 hover:text-destructive"
                  aria-label="Delete selected"
                  title="Delete selected"
                >
                  <Trash2 className="size-4" />
                </Button>
              </div>
            ) : (
              <>
                {!isConnectedView && (
                  <FilesBreadcrumb
                    projectId={projectId!}
                    folders={folders.data ?? []}
                    currentFolder={currentFolder}
                  />
                )}
                {isConnectedView && connectedBrowser.data && (
                  <ConnectedFilesBreadcrumb
                    projectId={projectId!}
                    source={connectedBrowser.data.source}
                    breadcrumbs={connectedBrowser.data.breadcrumbs}
                  />
                )}
              </>
            )}
          </div>

          {progress && (
            <div className="flex items-center gap-2 rounded-md border border-border bg-muted/30 px-3 py-2 text-sm text-muted-foreground">
              <Loader2 className="size-3.5 shrink-0 animate-spin text-primary" />
              <span className="font-medium text-foreground">
                Indexing {progress.inProgress}
                {progress.inProgress === 1 ? " file" : " files"}
              </span>
              <span aria-hidden="true">·</span>
              <span>
                {progress.done} / {progress.total} done
              </span>
              {progress.currentName && (
                <>
                  <span aria-hidden="true">·</span>
                  <span
                    className="min-w-0 truncate"
                    title={`Currently working on: ${progress.currentName}`}
                  >
                    {progress.currentName}
                  </span>
                </>
              )}
            </div>
          )}

          {isLoading ? (
            <Card className="h-32 animate-pulse bg-muted/20" />
          ) : isError ? (
            <Card className="p-6">
              <p className="text-sm text-destructive">
                Failed to load: {error?.message}
              </p>
            </Card>
          ) : !hasContent ? (
            <EmptyFolder
              canUpload={canModify && !isConnectedView && !!projectId}
              onUpload={fileUpload.open}
              uploading={fileUpload.busy}
            />
          ) : (
            <Card className="overflow-hidden p-0">
              {isConnectedView
                ? connectedFolders.map((folder) => (
                    <ConnectedFolderRow
                      key={folder.id}
                      folder={folder}
                      isUpdating={
                        (ignoreConnectedItem.isPending &&
                          ignoreConnectedItem.variables?.itemId === folder.id) ||
                        (restoreConnectedItem.isPending &&
                          restoreConnectedItem.variables?.itemId === folder.id)
                      }
                      onOpen={() =>
                        navigate(
                          `/projects/${projectId}/files/c/${sourceId}/f/${folder.id}`,
                        )
                      }
                      onIgnore={() => ignoreConnectedSourceItem(folder)}
                      onRestore={() => restoreConnectedSourceItem(folder)}
                    />
                  ))
                : childFolders.map((f) => {
                    const key = folderKey(f.id);
                    return (
                      <FolderRow
                        key={f.id}
                        folder={f}
                        childCount={fileCountByFolder[f.id] ?? 0}
                        canModify={canModify}
                        canDelete={canDelete}
                        selected={sel.isSelected(key)}
                        onRowClick={(e) => {
                          const open = () => navigate(`/projects/${projectId}/files/f/${f.id}`);
                          if (canDelete) sel.handleClick(key, e, open);
                          else open();
                        }}
                        onRowDoubleClick={() =>
                          navigate(`/projects/${projectId}/files/f/${f.id}`)
                        }
                        onRename={() => setRenameTarget(f)}
                        onDelete={() => setDeleteTarget(f)}
                        onArchiveRestore={() => setArchiveFolderTarget(f)}
                        onFileDrop={canModify ? moveDirectFileToFolder : undefined}
                      />
                    );
                  })}
              {!isConnectedView &&
                connectedRootSources.map((source) => (
                  <ConnectedSourceRootRow
                    key={source.id}
                    source={source}
                    isSyncing={
                      syncConnectedSource.isPending &&
                      syncConnectedSource.variables === source.id
                    }
                    isDisconnecting={
                      disconnectConnectedSource.isPending &&
                      disconnectConnectedSource.variables === source.id
                    }
                    onOpen={() =>
                      navigate(`/projects/${projectId}/files/c/${source.id}`)
                    }
                    onSync={() =>
                      syncConnectedSource.mutate(source.id, {
                        onSuccess: () =>
                          toast.success("Sync queued", {
                            description:
                              "Files and folders will update when the worker finishes.",
                          }),
                        onError: (err) =>
                          toast.error("Could not queue sync", {
                            description: err.detail(),
                          }),
                      })
                    }
                    onReconnect={() => navigate(`/projects/${projectId}/settings/sources`)}
                    onDisconnect={() => setDisconnectSourceTarget(source)}
                  />
                ))}
              {isConnectedView &&
                connectedFileEntries.map((entry) => (
                  <ConnectedFileRow
                    key={entry.item.id}
                    projectId={projectId!}
                    canRetry={canModify && !entry.item.ignored_at}
                    entry={entry}
                    isUpdating={
                      (ignoreConnectedItem.isPending &&
                        ignoreConnectedItem.variables?.itemId === entry.item.id) ||
                      (restoreConnectedItem.isPending &&
                        restoreConnectedItem.variables?.itemId === entry.item.id)
                    }
                    onIgnore={() => ignoreConnectedSourceItem(entry.item)}
                    onRestore={() => restoreConnectedSourceItem(entry.item)}
                  />
                ))}
              {!isConnectedView &&
                directFiles.map((file) => {
                  const key = fileKey(file.id);
                  return (
                    <FileRow
                      key={file.id}
                      projectId={projectId!}
                      file={file}
                      canModify={canModify && !isConnectedView}
                      canDelete={canDelete}
                      selected={!isConnectedView && sel.isSelected(key)}
                      onRowClick={
                        canDelete && !isConnectedView
                          ? (e) => sel.handleClick(key, e)
                          : undefined
                      }
                      onRowDoubleClick={() => openFile(file)}
                      onOpen={openFile}
                      onRename={
                        !isConnectedView && canModify
                          ? setRenameFileTarget
                          : undefined
                      }
                      onMove={
                        !isConnectedView && canModify ? setMoveFileTarget : undefined
                      }
                      onArchiveRestore={
                        !isConnectedView && canModify
                          ? setArchiveFileTarget
                          : undefined
                      }
                      onDeleted={() => sel.clear()}
                    />
                  );
                })}
            </Card>
          )}
        </section>
      </DropZone>

      {projectId && (
        <NewFolderDialog
          projectId={projectId}
          parentFolderId={folderId ?? null}
          open={newFolderOpen}
          onOpenChange={setNewFolderOpen}
        />
      )}
      {projectId && (
        <RenameFolderDialog
          projectId={projectId}
          folder={renameTarget}
          onOpenChange={(o) => !o && setRenameTarget(null)}
          onRenamed={() => sel.clear()}
        />
      )}
      {projectId && (
        <RenameFileDialog
          projectId={projectId}
          file={renameFileTarget}
          onOpenChange={(o) => !o && setRenameFileTarget(null)}
          onRenamed={() => sel.clear()}
        />
      )}
      {projectId && (
        <MoveFileDialog
          projectId={projectId}
          file={moveFileTarget}
          folders={folders.data ?? []}
          onMoved={() => sel.clear()}
          onOpenChange={(o) => !o && setMoveFileTarget(null)}
        />
      )}
      {projectId && (
        <DeleteFolderDialog
          projectId={projectId}
          folder={deleteTarget}
          fileCount={deleteTarget ? subtreeFileCount(deleteTarget) : 0}
          onOpenChange={(o) => !o && setDeleteTarget(null)}
          onDeleted={() => sel.clear()}
        />
      )}
      {projectId && (
        <ArchiveFolderDialog
          projectId={projectId}
          folder={archiveFolderTarget}
          onOpenChange={(o) => !o && setArchiveFolderTarget(null)}
          onChanged={() => sel.clear()}
        />
      )}
      {projectId && (
        <ArchiveFileDialog
          projectId={projectId}
          file={archiveFileTarget}
          open={!!archiveFileTarget}
          onOpenChange={(o) => !o && setArchiveFileTarget(null)}
          onChanged={() => sel.clear()}
        />
      )}
      {projectId && (
        <BulkDeleteDialog
          projectId={projectId}
          targets={selectionTargets}
          open={bulkDeleteOpen}
          onOpenChange={setBulkDeleteOpen}
          onDeleted={sel.clear}
        />
      )}
      <DisconnectSourceDialog
        source={disconnectSourceTarget}
        open={!!disconnectSourceTarget}
        isPending={disconnectConnectedSource.isPending}
        onOpenChange={(open) => {
          if (!open && !disconnectConnectedSource.isPending) {
            setDisconnectSourceTarget(null);
          }
        }}
        onConfirm={() => {
          if (!disconnectSourceTarget) return;
          disconnectConnectedSource.mutate(disconnectSourceTarget.id, {
            onSuccess: () => {
              toast.success("Connected source removed", {
                description: "Synced files were archived from active retrieval.",
              });
              setDisconnectSourceTarget(null);
            },
            onError: (err) =>
              toast.error("Could not remove source", {
                description: err.detail(),
              }),
          });
        }}
      />
    </PageContainer>
  );
}

function EmptyFolder({
  canUpload,
  onUpload,
  uploading,
}: {
  canUpload: boolean;
  onUpload: () => void;
  uploading: boolean;
}) {
  return (
    <Empty className="border py-12">
      <EmptyHeader>
        <EmptyTitle>{canUpload ? "Add files to your project" : "No data here yet"}</EmptyTitle>
        <EmptyDescription>
          {canUpload
            ? "Upload files to give your chats useful context. You can also drag files or folders here."
            : "Ask a project owner to add some files."}
        </EmptyDescription>
      </EmptyHeader>
      {canUpload && (
        <EmptyContent>
          <Button type="button" onClick={onUpload} disabled={uploading}>
            {uploading ? "Uploading…" : "Upload files"}
          </Button>
        </EmptyContent>
      )}
    </Empty>
  );
}

function ConnectedSourceRootRow({
  source,
  isSyncing,
  isDisconnecting,
  onOpen,
  onSync,
  onReconnect,
  onDisconnect,
}: {
  source: ConnectedSource;
  isSyncing: boolean;
  isDisconnecting: boolean;
  onOpen: () => void;
  onSync: () => void;
  /** Opens Sources in the settings, where the Google window starts. */
  onReconnect: () => void;
  onDisconnect: () => void;
}) {
  const openInDriveHref = source.root_external_id
    ? googleDriveFolderUrl(source.root_external_id)
    : null;

  return (
    <div className="group flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0 transition-colors hover:bg-muted/30">
      <div
        role="button"
        tabIndex={0}
        onClick={onOpen}
        onDoubleClick={onOpen}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onOpen();
          }
        }}
        className="flex min-w-0 flex-1 cursor-pointer items-center gap-3"
      >
        <div className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
          <Cloud className="size-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">
            {source.root_name || source.display_name}
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span>Google Drive</span>
            {source.last_sync_at ? (
              <>
                <span aria-hidden="true">·</span>
                <span>Synced {formatRelative(source.last_sync_at)}</span>
              </>
            ) : source.status === "syncing" ? (
              <>
                <span aria-hidden="true">·</span>
                <span>Sync queued</span>
              </>
            ) : (
              <>
                <span aria-hidden="true">·</span>
                <span>Not synced yet</span>
              </>
            )}
          </div>
          {source.last_error && (
            <div className="mt-1 line-clamp-1 text-xs text-destructive">
              {source.last_error}
            </div>
          )}
        </div>
      </div>
      <ConnectedSourceStatusIcon status={source.status} />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground"
            aria-label="Connected source actions"
            onClick={(e) => e.stopPropagation()}
          >
            <MoreVertical className="size-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="end"
          className="w-44"
          onClick={(e) => e.stopPropagation()}
        >
          {openInDriveHref && (
            <DropdownMenuItem asChild className="gap-2">
              <a
                href={openInDriveHref}
                target="_blank"
                rel="noreferrer"
                onClick={(e) => e.stopPropagation()}
              >

                Open in Drive
              </a>
            </DropdownMenuItem>
          )}
          <DropdownMenuItem
            disabled={isSyncing}
            onSelect={(e) => {
              e.stopPropagation();
              onSync();
            }}
            className="gap-2"
          >

            Sync
          </DropdownMenuItem>
          {source.can_reconnect && (
            <DropdownMenuItem
              onSelect={(e) => {
                e.stopPropagation();
                onReconnect();
              }}
              className="gap-2"
            >
              Reconnect
            </DropdownMenuItem>
          )}
          {source.can_disconnect && (
            <DropdownMenuItem
              disabled={isDisconnecting}
              onSelect={(e) => {
                e.stopPropagation();
                onDisconnect();
              }}
              className="gap-2 text-destructive focus:text-destructive"
            >

              Disconnect
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

function ConnectedFolderRow({
  folder,
  isUpdating,
  onOpen,
  onIgnore,
  onRestore,
}: {
  folder: ConnectedSourceItem;
  isUpdating: boolean;
  onOpen: () => void;
  onIgnore: () => void;
  onRestore: () => void;
}) {
  const ignored = Boolean(folder.ignored_at);
  return (
    <div
      className={cn(
        "group flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0 transition-colors hover:bg-muted/30",
        ignored && "opacity-65",
      )}
    >
      <div
        role="button"
        tabIndex={0}
        onClick={onOpen}
        onDoubleClick={onOpen}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onOpen();
          }
        }}
        className="flex min-w-0 flex-1 cursor-pointer items-center gap-3"
      >
        <div className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
          <FolderIcon className="size-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{folder.name}</div>
          <div className="mt-0.5 truncate text-xs text-muted-foreground">
            {ignored ? "Ignored folder" : "Connected folder"}
          </div>
        </div>
      </div>
      {ignored && (
        <Badge variant="secondary" className="shrink-0">
          Ignored
        </Badge>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground"
            aria-label="Connected folder actions"
            onClick={(e) => e.stopPropagation()}
          >
            <MoreVertical className="size-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="end"
          className="w-44"
          onClick={(e) => e.stopPropagation()}
        >
          <DropdownMenuItem asChild className="gap-2">
            <a
              href={connectedFolderUrl(folder)}
              target="_blank"
              rel="noreferrer"
              onClick={(e) => e.stopPropagation()}
            >

              Open in Drive
            </a>
          </DropdownMenuItem>
          {ignored ? (
            <DropdownMenuItem
              disabled={isUpdating}
              onSelect={(e) => {
                e.stopPropagation();
                onRestore();
              }}
              className="gap-2"
            >

              Restore sync
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem
              disabled={isUpdating}
              onSelect={(e) => {
                e.stopPropagation();
                onIgnore();
              }}
              className="gap-2 text-destructive focus:text-destructive"
            >

              Ignore folder
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

function ConnectedFileRow({
  projectId,
  canRetry,
  entry,
  isUpdating,
  onIgnore,
  onRestore,
}: {
  projectId: string;
  canRetry: boolean;
  entry: ConnectedSourceFileEntry;
  isUpdating: boolean;
  onIgnore: () => void;
  onRestore: () => void;
}) {
  const { item, file } = entry;
  const ignored = Boolean(item.ignored_at);
  const attachment = file.attachments[0];
  const openInDriveHref = connectedFileUrl(item, file);

  return (
    <div
      className={cn(
        "@container/file-row group flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-border px-4 py-3 last:border-b-0 transition-colors hover:bg-muted/30",
        ignored && "opacity-65",
      )}
    >
      <div className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
        <FileText className="size-4" />
      </div>
      <div className="min-w-0 flex-1">
        <FileNameLink projectId={projectId} file={file} />
        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          <FileTags tags={file.tags ?? []} summary={attachment?.summary} />
          {documentKindLabel(file.document_kind) && (
            <>
              <span>{documentKindLabel(file.document_kind)}</span>
              <span aria-hidden="true">·</span>
            </>
          )}
          <span>{formatBytes(file.byte_size)}</span>
          <span aria-hidden="true">·</span>
          <span>{ignored ? "Ignored file" : `Synced ${formatRelative(file.created_at)}`}</span>
        </div>
      </div>

      {ignored && (
        <Badge variant="secondary" className="shrink-0">
          Ignored
        </Badge>
      )}
      <FileBadges projectId={projectId} file={file} />
      <FileProcessingFeedback projectId={projectId} file={file} canRetry={canRetry}
        className="pl-12 @xl/file-row:pl-0" />
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon"
            className="size-8 text-muted-foreground"
            aria-label="Connected file actions"
            onClick={(e) => e.stopPropagation()}
          >
            <MoreVertical className="size-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="end"
          className="w-44"
          onClick={(e) => e.stopPropagation()}
        >
          {openInDriveHref && (
            <DropdownMenuItem asChild className="gap-2">
              <a
                href={openInDriveHref}
                target="_blank"
                rel="noreferrer"
                onClick={(e) => e.stopPropagation()}
              >

                Open in Drive
              </a>
            </DropdownMenuItem>
          )}
          {ignored ? (
            <DropdownMenuItem
              disabled={isUpdating}
              onSelect={(e) => {
                e.stopPropagation();
                onRestore();
              }}
              className="gap-2"
            >

              Restore sync
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem
              disabled={isUpdating}
              onSelect={(e) => {
                e.stopPropagation();
                onIgnore();
              }}
              className="gap-2 text-destructive focus:text-destructive"
            >

              Ignore file
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

function ConnectedFilesBreadcrumb({
  projectId,
  source,
  breadcrumbs,
}: {
  projectId: string;
  source: ConnectedSource;
  breadcrumbs: ConnectedSourceItem[];
}) {
  const sourceLabel = source.root_name || source.display_name;
  return (
    <nav className="flex items-center gap-1 text-sm" aria-label="Connected data breadcrumb">
      <Crumb to={`/projects/${projectId}/files`} active={false} label="Files" />
      <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" />
      <Crumb
        to={`/projects/${projectId}/files/c/${source.id}`}
        active={breadcrumbs.length === 0}
        label={sourceLabel}
      />
      {breadcrumbs.map((folder, index) => (
        <span key={folder.id} className="contents">
          <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" />
          <Crumb
            to={`/projects/${projectId}/files/c/${source.id}/f/${folder.id}`}
            active={index === breadcrumbs.length - 1}
            label={folder.name}
          />
        </span>
      ))}
    </nav>
  );
}

function Crumb({
  to,
  active,
  label,
}: {
  to: string;
  active: boolean;
  label: string;
}) {
  if (active) {
    return (
      <span className="truncate text-foreground" aria-current="page">
        {label}
      </span>
    );
  }
  return (
    <Link
      to={to}
      className="truncate text-muted-foreground hover:text-foreground focus-visible:outline-hidden focus-visible:underline"
    >
      {label}
    </Link>
  );
}

function ConnectedSourceStatusIcon({ status }: { status: string }) {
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

function DisconnectSourceDialog({
  source,
  open,
  isPending,
  onOpenChange,
  onConfirm,
}: {
  source: ConnectedSource | null;
  open: boolean;
  isPending: boolean;
  onOpenChange: (open: boolean) => void;
  onConfirm: () => void;
}) {
  return (
    <Dialog
      open={open}
      onOpenChange={(nextOpen) => {
        if (!isPending) onOpenChange(nextOpen);
      }}
    >
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Disconnect Google Drive source?</DialogTitle>
          <DialogDescription>
            This will disconnect{" "}
            <span className="font-semibold text-foreground">
              "{source?.display_name}"
            </span>{" "}
            and delete its files from this project, with their notes, suggestions and history.
            The folder in Google Drive is not changed, and you can connect it again.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            disabled={isPending}
            onClick={() => onOpenChange(false)}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            disabled={isPending}
            onClick={onConfirm}
          >
            {isPending ? "Disconnecting..." : "Disconnect source"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function connectedFolderUrl(folder: ConnectedSourceItem): string {
  const link = folder.provider_metadata.webViewLink;
  if (typeof link === "string" && link) return link;
  return googleDriveFolderUrl(folder.external_id);
}

function connectedFileUrl(
  item: ConnectedSourceItem,
  file: ProjectFile,
): string | null {
  const link = item.provider_metadata.webViewLink;
  if (typeof link === "string" && link) return link;
  return googleDriveUrl(file.external_id ?? item.external_id);
}

function googleDriveFolderUrl(folderId: string): string {
  return `https://drive.google.com/drive/folders/${encodeURIComponent(folderId)}`;
}
