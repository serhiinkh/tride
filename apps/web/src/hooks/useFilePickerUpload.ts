import { useQueryClient } from "@tanstack/react-query";
import { type ChangeEvent, useRef, useState } from "react";
import { toast } from "sonner";

import { uploadFiles } from "@/lib/folderUpload";

/** One picker shared by the Context menu and the empty-state upload action. */
export function useFilePickerUpload(projectId: string | undefined, folderId?: string) {
  const qc = useQueryClient();
  const inputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);

  const onChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const files = event.target.files ? Array.from(event.target.files) : [];
    event.target.value = "";
    if (!projectId || files.length === 0) return;

    setBusy(true);
    try {
      await uploadFiles(files, projectId, folderId ?? null, qc);
    } catch (error) {
      toast.error("Upload failed", {
        description: error instanceof Error ? error.message : String(error),
      });
    } finally {
      setBusy(false);
    }
  };

  const open = () => {
    if (projectId && !busy) inputRef.current?.click();
  };

  return { inputRef, onChange, open, busy };
}
