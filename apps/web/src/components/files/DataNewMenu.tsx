import { useQueryClient } from "@tanstack/react-query";
import {
  ChevronDown,
  FileText,
  FolderPlus,
  FolderUp,
  Plus,
  Upload,
} from "lucide-react";
import {
  type ChangeEvent,
  type FormEvent,
  type InputHTMLAttributes,
  useRef,
  useState,
} from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api, type ProjectFile } from "@/lib/api";
import { uploadFiles, uploadFolderFiles } from "@/lib/folderUpload";

type Props = {
  projectId: string;
  folderId?: string;
  onNewFolder: () => void;
  onCreatedTextFile: (file: ProjectFile) => void;
};

type TextFileExtension = ".md" | ".txt";

const directoryInputProps = {
  webkitdirectory: "",
  directory: "",
} as unknown as InputHTMLAttributes<HTMLInputElement>;

export function DataNewMenu({
  projectId,
  folderId,
  onNewFolder,
  onCreatedTextFile,
}: Props) {
  const qc = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [newFileName, setNewFileName] = useState("Untitled");
  const [newFileExtension, setNewFileExtension] =
    useState<TextFileExtension>(".md");
  const [newFileError, setNewFileError] = useState<string | null>(null);

  const currentFolderId = folderId ?? null;

  const onFilePick = async (e: ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = "";
    if (files.length === 0) return;

    setBusy(true);
    try {
      await uploadFiles(files, projectId, currentFolderId, qc);
    } catch (err) {
      toast.error("Upload failed", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setBusy(false);
    }
  };

  const onFolderPick = async (e: ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files ? Array.from(e.target.files) : [];
    e.target.value = "";
    if (files.length === 0) return;

    setBusy(true);
    try {
      await uploadFolderFiles(files, projectId, currentFolderId, qc);
    } catch (err) {
      toast.error("Folder upload failed", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setBusy(false);
    }
  };

  const resetNewFile = () => {
    setNewFileName("Untitled");
    setNewFileExtension(".md");
    setNewFileError(null);
  };

  const createTextFile = async (e: FormEvent) => {
    e.preventDefault();
    const basename = newFileName.trim();

    if (!basename) {
      setNewFileError("Name cannot be empty");
      return;
    }
    if (basename.includes("/") || basename.includes("\\")) {
      setNewFileError("Use a file name, not a path");
      return;
    }
    const filename = `${basename}${newFileExtension}`;

    setBusy(true);
    setNewFileError(null);
    try {
      const file = new File(
        [initialTextContent(basename, newFileExtension)],
        filename,
        {
          type: newFileExtension === ".md" ? "text/markdown" : "text/plain",
        },
      );
      const created = await api.files.upload(projectId, {
        file,
        folderId: currentFolderId ?? undefined,
      });
      await qc.invalidateQueries({ queryKey: ["projects", projectId, "files"] });
      resetNewFile();
      setNewFileOpen(false);
      onCreatedTextFile(created);
    } catch (err) {
      toast.error("Couldn't create file", {
        description: err instanceof Error ? err.message : String(err),
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <input
        ref={fileInputRef}
        type="file"
        multiple
        className="hidden"
        onChange={onFilePick}
        disabled={busy}
      />
      <input
        ref={folderInputRef}
        type="file"
        multiple
        className="hidden"
        onChange={onFolderPick}
        disabled={busy}
        {...directoryInputProps}
      />

      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="sm" disabled={busy}>
            <Plus data-icon="inline-start" />
            {busy ? "Working..." : "New"}
            <ChevronDown data-icon="inline-end" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-44">
          <DropdownMenuGroup>
            <DropdownMenuItem onSelect={onNewFolder} className="gap-2">
              <FolderPlus className="size-4" />
              New folder
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => setNewFileOpen(true)} className="gap-2">
              <FileText className="size-4" />
              New file
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={() => fileInputRef.current?.click()}
              className="gap-2"
            >
              <Upload className="size-4" />
              File upload
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={() => folderInputRef.current?.click()}
              className="gap-2"
            >
              <FolderUp className="size-4" />
              Folder upload
            </DropdownMenuItem>
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>

      <Dialog
        open={newFileOpen}
        onOpenChange={(open) => {
          if (busy) return;
          if (!open) resetNewFile();
          setNewFileOpen(open);
        }}
      >
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>New file</DialogTitle>
          </DialogHeader>

          <form onSubmit={createTextFile} className="flex flex-col gap-4">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="new-file-name">Name</Label>
              <div className="flex gap-2">
                <Input
                  id="new-file-name"
                  autoFocus
                  value={newFileName}
                  onChange={(event) => setNewFileName(event.target.value)}
                  placeholder="notes"
                  aria-invalid={!!newFileError}
                />
                <Select
                  value={newFileExtension}
                  onValueChange={(value) =>
                    setNewFileExtension(value as TextFileExtension)
                  }
                >
                  <SelectTrigger
                    className="w-24 shrink-0"
                    aria-label="File extension"
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      <SelectItem value=".md">.md</SelectItem>
                      <SelectItem value=".txt">.txt</SelectItem>
                    </SelectGroup>
                  </SelectContent>
                </Select>
              </div>
              {newFileError && (
                <p className="text-xs text-destructive">{newFileError}</p>
              )}
            </div>

            <DialogFooter>
              <Button
                type="button"
                variant="ghost"
                onClick={() => setNewFileOpen(false)}
                disabled={busy}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? "Creating..." : "Create"}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

function initialTextContent(basename: string, extension: TextFileExtension): string {
  const title = basename.trim() || "Untitled";
  if (extension === ".md") return `# ${title}\n`;
  return `${title}\n`;
}
