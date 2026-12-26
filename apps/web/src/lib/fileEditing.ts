import type { ProjectFile } from "@/lib/api";

type FileSource = Pick<ProjectFile, "filename" | "source_type" | "source_provider">;

/** The server changes only these files. Keep in step with `_ensure_editable_direct_upload`. */
export function isEditableDirectUpload(file: FileSource): boolean {
  if (file.source_type !== "direct_upload") return false;
  const name = file.filename.toLowerCase();
  return name.endsWith(".md") || name.endsWith(".txt");
}

/** Why a suggested update cannot be applied here, and what to do instead. */
export function readOnlyMessage(file: FileSource | undefined): string | null {
  if (!file || isEditableDirectUpload(file)) return null;
  if (file.source_type !== "direct_upload") {
    const source = file.source_provider === "google_drive" ? "Google Drive" : "its original source";
    return `This file is read-only in Tride. Make the change in ${source}, then dismiss this suggestion.`;
  }
  return "Tride can only change .md and .txt files. Upload a corrected version, then dismiss this suggestion.";
}
