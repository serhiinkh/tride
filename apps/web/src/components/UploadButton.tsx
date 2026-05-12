import { useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { uploadFiles } from "@/lib/folderUpload";

export function UploadButton({
  projectId,
  folderId,
}: {
  projectId: string;
  /** When set, uploads land in this folder. Undefined = project root. */
  folderId?: string;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);

  // Multi-select picker. Files run through the same shared
  // `uploadFiles` helper that the drag-drop walker uses, so the
  // allowlist filter, progress toast, error grouping, and query
  // invalidation all behave identically — one source of truth for
  // upload UX regardless of whether files arrived via drag or click.
  const onPick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    // CRITICAL: snapshot the FileList to a plain array BEFORE resetting
    // the input value. e.target.files is live — `value=""` clears it,
    // which would silently leave us with zero files to upload.
    const files = e.target.files ? Array.from(e.target.files) : [];
    // Reset so picking the same files twice still triggers onChange.
    e.target.value = "";
    if (files.length === 0) return;

    setBusy(true);
    try {
      await uploadFiles(files, projectId, folderId ?? null, qc);
    } catch (err) {
      toast.error("Upload failed", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        multiple
        className="hidden"
        onChange={onPick}
        disabled={busy}
      />
      <Button
        size="sm"
        onClick={() => inputRef.current?.click()}
        disabled={busy}
      >
        <Upload className="mr-1.5 size-3.5" />
        {busy ? "Uploading…" : "Upload files"}
      </Button>
    </>
  );
}
