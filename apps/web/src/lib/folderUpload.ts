import { type QueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { api, ApiError } from "@/lib/api";

const MAX_FILE_BYTES = 50 * 1024 * 1024;
// Refetch the file list every N uploads so rows appear as the walk
// progresses instead of all at once at the end. Folder invalidations are
// cheap and happen on every folder creation.
const FILE_REFRESH_EVERY = 5;
// Mirrors the backend allowlist (api/services/file_service.ALLOWED_EXTENSIONS).
// Files outside this list are skipped during a tree walk and reported in the
// final toast so the user understands what was left behind and why.
const ALLOWED_EXTENSIONS = new Set([
  ".pdf",
  ".docx",
  ".pptx",
  ".xlsx",
  ".md",
  ".txt",
  ".html",
  ".htm",
  ".adoc",
  ".tex",
  ".csv",
  ".png",
  ".jpg",
  ".jpeg",
  ".tif",
  ".tiff",
  ".bmp",
  ".webp",
]);

export const SUPPORTED_TYPES_SUMMARY =
  "PDF, Word, PowerPoint, Excel, CSV, Markdown, plain text, HTML, AsciiDoc, LaTeX, and common image formats";

export function isAllowedFilename(name: string): boolean {
  const dot = name.lastIndexOf(".");
  if (dot < 0) return false;
  return ALLOWED_EXTENSIONS.has(name.slice(dot).toLowerCase());
}

/**
 * Walk a `DataTransfer` (from a drop event), recreate any dropped folder
 * structure under `currentFolderId`, and upload every file.
 *
 * Folder conflicts merge — if a sibling folder already has the dropped
 * folder's name, we reuse it instead of failing on the unique constraint.
 *
 * Progress is communicated via a sticky sonner toast that updates as files
 * complete. Errors are collected and surfaced at the end so a single bad
 * file doesn't abort the whole tree.
 */
export async function uploadDropped(
  data: DataTransfer,
  projectId: string,
  currentFolderId: string | null,
  qc: QueryClient,
): Promise<void> {
  const entries = collectEntries(data);
  if (entries.length === 0) {
    // Older browsers don't expose DataTransferItem.webkitGetAsEntry. Fall
    // back to flat upload of `data.files`.
    await uploadFiles(Array.from(data.files), projectId, currentFolderId, qc);
    return;
  }

  // Pre-count uploadable files so the progress toast can show "n/N". Walks
  // the tree once collecting both supported (counted) and skipped files;
  // we surface the skip list in the final toast.
  const { count, skipped } = await scanTree(entries);
  if (count === 0) {
    if (skipped.length > 0) {
      toast.error(
        `No files uploaded. Skipped ${skipped.length} unsupported file${skipped.length === 1 ? "" : "s"}.`,
        { description: unsupportedSkipDescription(skipped) },
      );
    } else {
      toast.message("Nothing to upload", { description: "Folders were empty." });
    }
    return;
  }

  const ctx: ProgressCtx = {
    projectId,
    qc,
    total: count,
    completed: 0,
    failed: [],
    skipped,
    toastId: toast.loading(`Uploading 0 / ${count}…`),
  };

  for (const entry of entries) {
    await uploadEntry(entry, ctx, currentFolderId);
  }

  finishToast(ctx);
  invalidateAll(ctx);
}

// ---- internals ----

type ProgressCtx = {
  projectId: string;
  qc: QueryClient;
  total: number;
  completed: number;
  failed: { name: string; reason: string }[];
  /** Files dropped but not uploaded because their extension isn't on the
   *  allowlist. Surfaced in the final toast so the user knows what was
   *  left behind. Not counted in `total`. */
  skipped: string[];
  toastId: string | number;
};

function collectEntries(data: DataTransfer): FileSystemEntry[] {
  // `items` carries the entry API; fall back to nothing if unavailable.
  if (!data.items?.length) return [];
  return Array.from(data.items)
    .map((item) => item.webkitGetAsEntry?.() ?? null)
    .filter((e): e is FileSystemEntry => e != null);
}

async function uploadEntry(
  entry: FileSystemEntry,
  ctx: ProgressCtx,
  parentFolderId: string | null,
): Promise<void> {
  if (entry.isDirectory) {
    const folder = await ensureFolder(
      ctx.projectId,
      parentFolderId,
      entry.name,
    );
    // Show the new folder right away so users see structure appear as the
    // walk descends, not just after the last file finishes.
    invalidateFolders(ctx);
    const children = await readDirectoryEntries(entry as FileSystemDirectoryEntry);
    for (const child of children) {
      await uploadEntry(child, ctx, folder);
    }
    return;
  }

  // Allowlist gate. Already counted as a skip during scanTree, so just
  // bail without bumping any counter.
  if (!isAllowedFilename(entry.name)) return;

  // file entry
  let file: File;
  try {
    file = await fileFromEntry(entry as FileSystemFileEntry);
  } catch (err) {
    ctx.failed.push({ name: entry.name, reason: String(err) });
    bumpToast(ctx);
    return;
  }

  if (file.size > MAX_FILE_BYTES) {
    ctx.failed.push({ name: file.name, reason: "exceeds size limit" });
    bumpToast(ctx);
    return;
  }

  try {
    await api.files.upload(ctx.projectId, {
      file,
      folderId: parentFolderId ?? undefined,
    });
  } catch (err) {
    const reason = err instanceof ApiError ? err.detail() : String(err);
    ctx.failed.push({ name: file.name, reason });
  } finally {
    bumpToast(ctx);
  }
}

async function ensureFolder(
  projectId: string,
  parentFolderId: string | null,
  name: string,
): Promise<string> {
  const created = await api.folders.create(projectId, {
    name,
    parent_folder_id: parentFolderId,
  });
  return created.id;
}

function readDirectoryEntries(
  dir: FileSystemDirectoryEntry,
): Promise<FileSystemEntry[]> {
  // The reader API returns chunks of children — keep calling until empty.
  return new Promise((resolve, reject) => {
    const reader = dir.createReader();
    const out: FileSystemEntry[] = [];
    const next = () => {
      reader.readEntries((batch) => {
        if (batch.length === 0) return resolve(out);
        out.push(...batch);
        next();
      }, reject);
    };
    next();
  });
}

function fileFromEntry(entry: FileSystemFileEntry): Promise<File> {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

type ScanResult = { count: number; skipped: string[] };

/** Walk the dropped tree once, returning both the count of uploadable
 *  files (anything matching the allowlist) and the names of files we
 *  skipped because of their extension. */
async function scanTree(entries: FileSystemEntry[]): Promise<ScanResult> {
  let count = 0;
  const skipped: string[] = [];
  for (const e of entries) {
    if (e.isFile) {
      if (isAllowedFilename(e.name)) count += 1;
      else skipped.push(e.name);
    } else if (e.isDirectory) {
      const children = await readDirectoryEntries(e as FileSystemDirectoryEntry);
      const sub = await scanTree(children);
      count += sub.count;
      skipped.push(...sub.skipped);
    }
  }
  return { count, skipped };
}

/**
 * Upload a flat list of files (no folder structure). Used by:
 *  - the file picker in the Context "New" menu,
 *  - the drop walker's fallback path when DataTransferItem.webkitGetAsEntry
 *    isn't available (older browsers).
 *
 * Same toast progress + allowlist + query-invalidation behavior as the
 * drop walker, just without folder traversal.
 */
export async function uploadFiles(
  files: File[],
  projectId: string,
  folderId: string | null,
  qc: QueryClient,
): Promise<void> {
  const allowed = files.filter((f) => isAllowedFilename(f.name));
  const skipped = files.filter((f) => !isAllowedFilename(f.name)).map((f) => f.name);
  if (allowed.length === 0) {
    if (skipped.length > 0) {
      toast.error(
        `No files uploaded. Skipped ${skipped.length} unsupported file${skipped.length === 1 ? "" : "s"}.`,
        { description: unsupportedSkipDescription(skipped) },
      );
    }
    return;
  }
  const ctx: ProgressCtx = {
    projectId,
    qc,
    total: allowed.length,
    completed: 0,
    failed: [],
    skipped,
    toastId: toast.loading(`Uploading 0 / ${allowed.length}…`),
  };
  for (const file of allowed) {
    if (file.size > MAX_FILE_BYTES) {
      ctx.failed.push({ name: file.name, reason: "exceeds size limit" });
      bumpToast(ctx);
      continue;
    }
    try {
      await api.files.upload(projectId, {
        file,
        folderId: folderId ?? undefined,
      });
    } catch (err) {
      const reason = err instanceof ApiError ? err.detail() : String(err);
      ctx.failed.push({ name: file.name, reason });
    } finally {
      bumpToast(ctx);
    }
  }
  finishToast(ctx);
  invalidateAll(ctx);
}

/**
 * Upload files selected through a directory picker. Chromium/WebKit expose
 * `webkitRelativePath`, which lets us recreate the selected folder tree under
 * the current folder. If a browser omits relative paths, fall back to a flat
 * multi-file upload.
 */
export async function uploadFolderFiles(
  files: File[],
  projectId: string,
  currentFolderId: string | null,
  qc: QueryClient,
): Promise<void> {
  if (!files.some((file) => file.webkitRelativePath)) {
    await uploadFiles(files, projectId, currentFolderId, qc);
    return;
  }

  const allowed = files.filter((f) => isAllowedFilename(f.name));
  const skipped = files.filter((f) => !isAllowedFilename(f.name)).map((f) => f.name);
  if (allowed.length === 0) {
    if (skipped.length > 0) {
      toast.error(
        `No files uploaded. Skipped ${skipped.length} unsupported file${skipped.length === 1 ? "" : "s"}.`,
        { description: unsupportedSkipDescription(skipped) },
      );
    }
    return;
  }

  const ctx: ProgressCtx = {
    projectId,
    qc,
    total: allowed.length,
    completed: 0,
    failed: [],
    skipped,
    toastId: toast.loading(`Uploading 0 / ${allowed.length}…`),
  };
  const folderCache = new Map<string, string | null>([["", currentFolderId]]);

  for (const file of allowed) {
    if (file.size > MAX_FILE_BYTES) {
      ctx.failed.push({ name: file.name, reason: "exceeds size limit" });
      bumpToast(ctx);
      continue;
    }

    try {
      const targetFolderId = await ensureRelativeFolderPath(
        file,
        ctx,
        folderCache,
      );
      await api.files.upload(projectId, {
        file,
        folderId: targetFolderId ?? undefined,
      });
    } catch (err) {
      const reason = err instanceof ApiError ? err.detail() : String(err);
      ctx.failed.push({ name: file.name, reason });
    } finally {
      bumpToast(ctx);
    }
  }

  finishToast(ctx);
  invalidateAll(ctx);
}

async function ensureRelativeFolderPath(
  file: File,
  ctx: ProgressCtx,
  folderCache: Map<string, string | null>,
): Promise<string | null> {
  const parts = (file.webkitRelativePath || file.name).split("/").filter(Boolean);
  const folderParts = parts.slice(0, -1);
  let parentId = folderCache.get("") ?? null;
  let cacheKey = "";

  for (const part of folderParts) {
    cacheKey = cacheKey ? `${cacheKey}/${part}` : part;
    const cached = folderCache.get(cacheKey);
    if (cached !== undefined) {
      parentId = cached;
      continue;
    }

    parentId = await ensureFolder(ctx.projectId, parentId, part);
    folderCache.set(cacheKey, parentId);
    invalidateFolders(ctx);
  }

  return parentId;
}

function bumpToast(ctx: ProgressCtx) {
  ctx.completed += 1;
  toast.loading(`Uploading ${ctx.completed} / ${ctx.total}…`, {
    id: ctx.toastId,
  });
  // Periodic file-list refresh so the user sees rows arrive instead of
  // waiting for the whole batch.
  if (ctx.completed % FILE_REFRESH_EVERY === 0) invalidateFiles(ctx);
}

function invalidateFolders(ctx: ProgressCtx) {
  void ctx.qc.invalidateQueries({
    queryKey: ["projects", ctx.projectId, "folders"],
  });
}

function invalidateFiles(ctx: ProgressCtx) {
  void ctx.qc.invalidateQueries({
    queryKey: ["projects", ctx.projectId, "files"],
  });
}

function invalidateAll(ctx: ProgressCtx) {
  invalidateFolders(ctx);
  invalidateFiles(ctx);
}

function finishToast(ctx: ProgressCtx) {
  const ok = ctx.completed - ctx.failed.length;
  const skipNote =
    ctx.skipped.length > 0
      ? unsupportedSkipDescription(ctx.skipped)
      : null;

  if (ctx.failed.length === 0) {
    const heading =
      ctx.skipped.length > 0
        ? `Uploaded ${ok}, skipped ${ctx.skipped.length}`
        : `Uploaded ${ok} ${ok === 1 ? "file" : "files"}`;
    if (skipNote) {
      toast.warning(heading, { id: ctx.toastId, description: skipNote });
    } else {
      toast.success(heading, { id: ctx.toastId });
    }
  } else {
    const failNote = ctx.failed
      .slice(0, 5)
      .map((f) => `${f.name}: ${f.reason}`)
      .join(" · ");
    const heading =
      ctx.skipped.length > 0
        ? `${ok} uploaded, ${ctx.failed.length} failed, ${ctx.skipped.length} skipped`
        : `${ok} uploaded, ${ctx.failed.length} failed`;
    toast.error(heading, {
      id: ctx.toastId,
      description: skipNote ? `${failNote} · ${skipNote}` : failNote,
    });
  }
}

/** Format a "skipped because unsupported" sentence for the toast description.
 *  Lists up to a few names so the user can spot the offenders without
 *  exploding the toast. */
function unsupportedSkipDescription(names: string[]): string {
  const sample = names.slice(0, 3).join(", ");
  const more = names.length > 3 ? ` and ${names.length - 3} more` : "";
  return `Unsupported types (${sample}${more}). Supported: ${SUPPORTED_TYPES_SUMMARY}.`;
}
