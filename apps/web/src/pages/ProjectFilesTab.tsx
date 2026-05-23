import { useQueryClient } from "@tanstack/react-query";
import {
  CheckSquare,
  FileText,
  Loader2,
  Trash2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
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
import { SuggestedUpdatesPanel } from "@/components/files/SuggestedUpdatesPanel";
import { FileRow, isEditableDirectUpload } from "@/components/FileRow";
import { PageContainer } from "@/components/PageContainer";
import { PageHeader } from "@/components/PageHeader";
import { SimpleTextFileEditor } from "@/components/SimpleTextFileEditor";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useFiles, useUpdateFileMetadata } from "@/hooks/useFiles";
import { useFolders } from "@/hooks/useFolders";
import { useProject } from "@/hooks/useProjects";
import { useRowSelection } from "@/hooks/useRowSelection";
import { uploadDropped } from "@/lib/folderUpload";
import { type Folder, type ProjectFile } from "@/lib/api";

// Selection keys are prefixed by kind so a folder and a file with the same
// UUID (impossible in practice, but cheap insurance) can't collide.
const folderKey = (id: string) => `folder:${id}`;
const fileKey = (id: string) => `file:${id}`;

export function ProjectFilesTab() {
  const { projectId, folderId } = useParams<{ projectId: string; folderId?: string }>();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const project = useProject(projectId);
  const folders = useFolders(projectId);
  const moveFile = useUpdateFileMetadata(projectId ?? "");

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

  const currentFolder = folderId
    ? folders.data?.find((f) => f.id === folderId)
    : undefined;

  // Direct child folders of the current location (parent_folder_id matches).
  const childFolders = useMemo(() => {
    if (!folders.data) return [];
    return folders.data
      .filter((f) =>
        folderId ? f.parent_folder_id === folderId : f.parent_folder_id === null,
      )
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [folders.data, folderId]);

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
  const [editTarget, setEditTarget] = useState<ProjectFile | null>(null);
  const [renameFileTarget, setRenameFileTarget] = useState<ProjectFile | null>(null);
  const [moveFileTarget, setMoveFileTarget] = useState<ProjectFile | null>(null);
  const [archiveFileTarget, setArchiveFileTarget] = useState<ProjectFile | null>(null);

  const directFiles = useMemo(
    () => (files.data ?? []).filter((file) => file.source_type === "direct_upload"),
    [files.data],
  );
  const connectedFiles = useMemo(
    () => (files.data ?? []).filter((file) => file.source_type !== "direct_upload"),
    [files.data],
  );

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
    // eslint-disable-next-line react-hooks/exhaustive-deps -- intentional: only respond to folderId change
  }, [folderId]);

  // Cmd/Ctrl+A selects everything visible. Document-level listener since
  // the list rows aren't focusable as a single unit.
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const meta = e.metaKey || e.ctrlKey;
      if (!meta || e.key !== "a") return;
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
  }, [orderedKeys, sel]);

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
    if (!canModify) return;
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

  const isLoading = folders.isLoading || files.isLoading;
  const isError = folders.isError || files.isError;
  const error = folders.error ?? files.error;
  const hasContent = childFolders.length > 0 || (files.data?.length ?? 0) > 0;
  const hasDirectContent = childFolders.length > 0 || directFiles.length > 0;
  const allSelected = sel.count > 0 && sel.count === orderedKeys.length;

  if (projectId && editTarget) {
    return (
      <PageContainer className="scrollbar-thin scrollbar-stable">
        <SimpleTextFileEditor
          projectId={projectId}
          file={editTarget}
          onBack={() => setEditTarget(null)}
        />
      </PageContainer>
    );
  }

  return (
    <PageContainer className="scrollbar-thin scrollbar-stable">
      <DropZone onDrop={onDrop} disabled={!canModify}>
        <section className="flex flex-col gap-3">
          <PageHeader
            title="Data"
            description="Project sources, folders, and synced context."
            actions={
              canModify && projectId && (
                <DataNewMenu
                  projectId={projectId}
                  folderId={folderId}
                  onNewFolder={() => setNewFolderOpen(true)}
                  onCreatedTextFile={setEditTarget}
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
                <FilesBreadcrumb
                  projectId={projectId!}
                  folders={folders.data ?? []}
                  currentFolder={currentFolder}
                />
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

          {projectId && (
            <SuggestedUpdatesPanel
              projectId={projectId}
              files={allFiles.data ?? []}
            />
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
            <EmptyFolder canUpload={canModify} />
          ) : (
            <div className="flex flex-col gap-3">
              {hasDirectContent && (
                <Card className="overflow-hidden p-0">
                  {childFolders.map((f) => {
                    const key = folderKey(f.id);
                    return (
                      <FolderRow
                        key={f.id}
                        folder={f}
                        childCount={fileCountByFolder[f.id] ?? 0}
                        canModify={canModify}
                        selected={sel.isSelected(key)}
                        onRowClick={(e) =>
                          sel.handleClick(key, e, () =>
                            navigate(`/projects/${projectId}/files/f/${f.id}`),
                          )
                        }
                        onRowDoubleClick={() =>
                          navigate(`/projects/${projectId}/files/f/${f.id}`)
                        }
                        onRename={() => setRenameTarget(f)}
                        onDelete={() => setDeleteTarget(f)}
                        onArchiveRestore={() => setArchiveFolderTarget(f)}
                        onFileDrop={
                          canModify ? moveDirectFileToFolder : undefined
                        }
                      />
                    );
                  })}
                  {directFiles.map((file) => {
                    const key = fileKey(file.id);
                    return (
                      <FileRow
                        key={file.id}
                        projectId={projectId!}
                        file={file}
                        canDelete={canModify}
                        selected={sel.isSelected(key)}
                        onRowClick={
                          canModify ? (e) => sel.handleClick(key, e) : undefined
                        }
                        onRowDoubleClick={() => {
                          if (canModify && isEditableDirectUpload(file)) {
                            setEditTarget(file);
                          }
                        }}
                        onEdit={canModify ? setEditTarget : undefined}
                        onRename={canModify ? setRenameFileTarget : undefined}
                        onMove={canModify ? setMoveFileTarget : undefined}
                        onArchiveRestore={
                          canModify ? setArchiveFileTarget : undefined
                        }
                        onDeleted={() => sel.clear()}
                      />
                    );
                  })}
                </Card>
              )}

              {connectedFiles.length > 0 && (
                <ConnectedFilesSection
                  projectId={projectId!}
                  files={connectedFiles}
                />
              )}
            </div>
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
    </PageContainer>
  );
}

function EmptyFolder({ canUpload }: { canUpload: boolean }) {
  return (
    <Card className="flex flex-col items-center justify-center gap-3 p-12 text-center">
      <div className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-foreground">
        <FileText className="size-6" />
      </div>
      <div>
        <h3 className="text-base font-semibold">No data here yet</h3>
        <p className="mt-1 text-sm text-muted-foreground">
          {canUpload
            ? "Drop files or folders anywhere here to upload."
            : "Ask a project owner to add some files."}
        </p>
      </div>
    </Card>
  );
}

function ConnectedFilesSection({
  projectId,
  files,
}: {
  projectId: string;
  files: ProjectFile[];
}) {
  return (
    <Card className="overflow-hidden p-0">
      <Accordion type="single" collapsible defaultValue="connected">
        <AccordionItem value="connected" className="border-b-0">
          <AccordionTrigger className="px-4">
            Connected data ({files.length})
          </AccordionTrigger>
          <AccordionContent className="pb-0">
            <div className="border-t border-border">
              {files.map((file) => (
                <FileRow
                  key={file.id}
                  projectId={projectId}
                  file={file}
                  canDelete={false}
                />
              ))}
            </div>
          </AccordionContent>
        </AccordionItem>
      </Accordion>
    </Card>
  );
}
