import { Upload } from "lucide-react";
import { useRef } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { useUploadFile } from "@/hooks/useFiles";
import { formatBytes } from "@/lib/utils";

// Matches the backend's MAX_FILE_BYTES default (50 MB). If you change one,
// change the other — they're not currently exchanged via API.
const MAX_FILE_BYTES = 50 * 1024 * 1024;

export function UploadButton({ projectId }: { projectId: string }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const upload = useUploadFile(projectId);

  const onPickFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    // Reset the input value so picking the same file twice still triggers onChange.
    e.target.value = "";
    if (!file) return;

    if (file.size > MAX_FILE_BYTES) {
      toast.error(
        `File too large (${formatBytes(file.size)}). Max ${formatBytes(MAX_FILE_BYTES)}.`,
      );
      return;
    }

    upload.mutate(
      { file },
      {
        onSuccess: () => toast.success(`Uploaded ${file.name}`),
        onError: (err) => toast.error(`Upload failed: ${err.detail()}`),
      },
    );
  };

  return (
    <>
      <input
        ref={inputRef}
        type="file"
        className="hidden"
        onChange={onPickFile}
        disabled={upload.isPending}
      />
      <Button
        onClick={() => inputRef.current?.click()}
        disabled={upload.isPending}
      >
        <Upload className="mr-1.5 h-4 w-4" />
        {upload.isPending ? "Uploading…" : "Upload file"}
      </Button>
    </>
  );
}
