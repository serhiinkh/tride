import type { ProjectFile } from "@/lib/api";

type FileSource = Pick<ProjectFile, "filename" | "source_type" | "source_provider">;

/** The server changes only these files. Keep in step with `_ensure_editable_direct_upload`. */
export function isEditableDirectUpload(file: FileSource): boolean {
  if (file.source_type !== "direct_upload") return false;
  const name = file.filename.toLowerCase();
  return name.endsWith(".md") || name.endsWith(".txt");
}

/** What happens to a suggestion for a file that Tride cannot edit. */
export function readOnlyMessage(file: FileSource | undefined): string | null {
  if (!file || isEditableDirectUpload(file)) return null;
  const change =
    file.source_type === "direct_upload"
      ? "upload a corrected version"
      : `change it in ${file.source_provider === "google_drive" ? "Google Drive" : "its original source"}`;
  return `Tride cannot edit this file. Add the correction as a note, or ${change} and mark this as done.`;
}

export function googleDriveUrl(externalId: string | null): string | null {
  if (!externalId) return null;
  return `https://drive.google.com/open?id=${encodeURIComponent(externalId)}`;
}
