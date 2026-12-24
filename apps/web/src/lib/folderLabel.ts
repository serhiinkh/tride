import type { Folder } from "@/lib/api";

/** A folder's path as people read it, like "Meetings/December". */
export function folderLabel(folder: Pick<Folder, "display_path" | "name">): string {
  return folder.display_path === "/"
    ? folder.name
    : folder.display_path.replace(/^\/|\/$/g, "");
}
