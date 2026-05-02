import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Trash2,
  UploadCloud,
  Eye,
  Plus,
  Pencil,
  Loader2,
  Link2,
} from "lucide-react";
import {
  api,
  ApiError,
  type ChunkOut,
  type FileOut,
  type VectorStoreFileOut,
  type VectorStoreOut,
} from "@/lib/api";
import { useStore } from "@/lib/store";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { StatusBadge } from "@/components/StatusBadge";
import { cn, formatBytes, formatRelative, shortId } from "@/lib/utils";

export function DataLibraryPage() {
  const apiKey = useStore((s) => s.apiKey);
  if (!apiKey) {
    return (
      <div className="flex h-full items-center justify-center">
        <p className="text-sm text-muted-foreground">
          Set your API key in Settings to manage files and stores.
        </p>
      </div>
    );
  }
  return (
    <div className="h-full p-6">
      <Tabs defaultValue="files" className="flex h-full flex-col">
        <TabsList className="self-start">
          <TabsTrigger value="files">Files</TabsTrigger>
          <TabsTrigger value="stores">Vector Stores</TabsTrigger>
        </TabsList>
        <TabsContent value="files" className="flex-1 overflow-hidden">
          <FilesTab />
        </TabsContent>
        <TabsContent value="stores" className="flex-1 overflow-hidden">
          <StoresTab />
        </TabsContent>
      </Tabs>
    </div>
  );
}

// ---------- Files ----------

function FilesTab() {
  const [files, setFiles] = useState<FileOut[]>([]);
  const [stores, setStores] = useState<VectorStoreOut[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewFile, setPreviewFile] = useState<FileOut | null>(null);
  const [attachFile, setAttachFile] = useState<FileOut | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  const refresh = useCallback(async () => {
    const [f, s] = await Promise.all([api.listFiles(), api.listStores()]);
    setFiles(f);
    setStores(s);
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const upload = async (fileList: FileList | File[]) => {
    setBusy(true);
    setError(null);
    try {
      for (const f of Array.from(fileList)) {
        await api.uploadFile(f);
      }
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    setError(null);
    try {
      await api.deleteFile(id);
      await refresh();
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        const force = window.confirm(
          "File is attached to vector stores. Delete anyway and detach from all stores?",
        );
        if (force) {
          await api.deleteFile(id, true);
          await refresh();
        }
      } else {
        setError(e instanceof Error ? e.message : "Delete failed");
      }
    }
  };

  return (
    <div className="flex h-full flex-col gap-4 pt-4">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          if (e.dataTransfer.files.length > 0) upload(e.dataTransfer.files);
        }}
        className={cn(
          "flex items-center justify-between gap-4 rounded-lg border border-dashed p-4 transition-colors",
          dragOver && "border-primary bg-primary/5",
        )}
      >
        <div className="flex items-center gap-3">
          <UploadCloud className="h-5 w-5 text-muted-foreground" />
          <div>
            <div className="text-sm font-medium">Upload files</div>
            <div className="text-xs text-muted-foreground">
              Drag &amp; drop or click. SHA-256 dedup, 50 MB max per file.
            </div>
          </div>
        </div>
        <Button onClick={() => inputRef.current?.click()} disabled={busy}>
          {busy && <Loader2 className="h-4 w-4 animate-spin" />}
          Choose files
        </Button>
        <input
          ref={inputRef}
          type="file"
          multiple
          className="hidden"
          onChange={(e) => e.target.files && upload(e.target.files)}
        />
      </div>

      {error && (
        <div className="rounded-md border border-destructive/50 bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </div>
      )}

      <div className="grid flex-1 grid-cols-1 gap-3 overflow-y-auto pr-1 scrollbar-thin md:grid-cols-2 xl:grid-cols-3">
        {files.length === 0 && (
          <div className="col-span-full py-12 text-center text-sm text-muted-foreground">
            No files yet.
          </div>
        )}
        {files.map((f) => (
          <Card key={f.id} className="p-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{f.filename}</div>
                <div className="mt-1 flex items-center gap-2 text-[11px] text-muted-foreground">
                  <span className="font-mono">{shortId(f.id)}</span>
                  <span>·</span>
                  <span>{formatBytes(f.byte_size)}</span>
                  <span>·</span>
                  <span>{formatRelative(f.created_at)}</span>
                </div>
                <div className="mt-1 truncate font-mono text-[10px] text-muted-foreground/70">
                  sha {f.sha256.slice(0, 12)}…
                </div>
              </div>
            </div>
            <div className="mt-3 flex gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setAttachFile(f)}
              >
                <Link2 className="h-3.5 w-3.5" />
                Attach
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setPreviewFile(f)}
              >
                <Eye className="h-3.5 w-3.5" />
                Preview
              </Button>
              <Button
                variant="ghost"
                size="icon"
                className="ml-auto text-muted-foreground hover:text-destructive"
                onClick={() => remove(f.id)}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          </Card>
        ))}
      </div>

      {previewFile && (
        <ChunksPreviewDialog
          file={previewFile}
          stores={stores}
          onClose={() => setPreviewFile(null)}
        />
      )}
      {attachFile && (
        <AttachDialog
          file={attachFile}
          stores={stores}
          onClose={(changed) => {
            setAttachFile(null);
            if (changed) refresh();
          }}
        />
      )}
    </div>
  );
}

function ChunksPreviewDialog({
  file,
  stores,
  onClose,
}: {
  file: FileOut;
  stores: VectorStoreOut[];
  onClose: () => void;
}) {
  const [chunks, setChunks] = useState<ChunkOut[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listChunks(file.id)
      .then(setChunks)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed"));
  }, [file.id]);

  const storeName = (id: string) =>
    stores.find((s) => s.id === id)?.name ?? shortId(id);

  return (
    <Dialog open onOpenChange={() => onClose()}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle className="truncate">{file.filename}</DialogTitle>
          <DialogDescription>
            How the engine sees your file after Docling parsing + chunking.
          </DialogDescription>
        </DialogHeader>
        <div className="max-h-[60vh] overflow-y-auto rounded-md border scrollbar-thin">
          {error && (
            <div className="p-4 text-xs text-destructive">{error}</div>
          )}
          {!chunks && !error && (
            <div className="p-6 text-center text-xs text-muted-foreground">
              <Loader2 className="mx-auto h-4 w-4 animate-spin" />
            </div>
          )}
          {chunks && chunks.length === 0 && (
            <div className="p-6 text-center text-xs text-muted-foreground">
              File hasn't been attached / chunked yet.
            </div>
          )}
          {chunks &&
            chunks.map((c) => (
              <div key={c.id} className="border-b p-3 last:border-b-0">
                <div className="mb-2 flex items-center gap-2 text-[10px] font-mono uppercase text-muted-foreground">
                  <span>chunk #{c.ordinal}</span>
                  <span>·</span>
                  <span>{storeName(c.vector_store_id)}</span>
                  {c.page_no != null && (
                    <>
                      <span>·</span>
                      <span>p.{c.page_no}</span>
                    </>
                  )}
                </div>
                <div className="whitespace-pre-wrap text-sm leading-relaxed">
                  {c.content}
                </div>
              </div>
            ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}

function AttachDialog({
  file,
  stores,
  onClose,
}: {
  file: FileOut;
  stores: VectorStoreOut[];
  onClose: (changed: boolean) => void;
}) {
  const [storeId, setStoreId] = useState(stores[0]?.id ?? "");
  const [attributes, setAttributes] = useState("{}");
  const [strategy, setStrategy] = useState('{"type":"auto"}');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const attrs = JSON.parse(attributes || "{}");
      const strat = JSON.parse(strategy || '{"type":"auto"}');
      await api.attachFile(storeId, {
        file_id: file.id,
        attributes: attrs,
        chunking_strategy: strat,
      });
      onClose(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Attach failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={() => onClose(false)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Attach to vector store</DialogTitle>
          <DialogDescription className="truncate">
            {file.filename}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3">
          <div>
            <Label>Vector store</Label>
            <select
              value={storeId}
              onChange={(e) => setStoreId(e.target.value)}
              className="mt-1.5 flex h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
            >
              {stores.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <Label>Attributes (JSON)</Label>
            <Textarea
              value={attributes}
              onChange={(e) => setAttributes(e.target.value)}
              className="mt-1.5 font-mono text-xs"
              rows={3}
            />
          </div>
          <div>
            <Label>Chunking strategy (JSON)</Label>
            <Textarea
              value={strategy}
              onChange={(e) => setStrategy(e.target.value)}
              className="mt-1.5 font-mono text-xs"
              rows={3}
            />
          </div>
          {error && (
            <div className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
              {error}
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={() => onClose(false)}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={busy || !storeId}>
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
            Attach
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ---------- Stores ----------

function StoresTab() {
  const [stores, setStores] = useState<VectorStoreOut[]>([]);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    setStores(await api.listStores());
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const create = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.createStore({ name, description: desc || undefined });
      setName("");
      setDesc("");
      setCreating(false);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Create failed");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (id: string) => {
    if (!window.confirm("Delete store and all its chunks?")) return;
    await api.deleteStore(id);
    await refresh();
  };

  return (
    <div className="flex h-full flex-col gap-4 pt-4">
      <div className="flex justify-between">
        <div className="text-sm text-muted-foreground">
          Vector stores group attached files. Embedding dim is set at creation.
        </div>
        <Button onClick={() => setCreating(true)}>
          <Plus className="h-4 w-4" />
          New store
        </Button>
      </div>

      <div className="grid flex-1 grid-cols-1 gap-3 overflow-y-auto pr-1 scrollbar-thin md:grid-cols-2 xl:grid-cols-3">
        {stores.length === 0 && (
          <div className="col-span-full py-12 text-center text-sm text-muted-foreground">
            No vector stores yet.
          </div>
        )}
        {stores.map((s) => (
          <StoreCard key={s.id} store={s} onDelete={() => remove(s.id)} />
        ))}
      </div>

      <Dialog open={creating} onOpenChange={setCreating}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New vector store</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div>
              <Label>Name</Label>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. product-docs"
                className="mt-1.5"
              />
            </div>
            <div>
              <Label>Description (optional)</Label>
              <Textarea
                value={desc}
                onChange={(e) => setDesc(e.target.value)}
                className="mt-1.5"
                rows={3}
              />
            </div>
            {error && (
              <div className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
                {error}
              </div>
            )}
          </div>
          <DialogFooter>
            <Button variant="ghost" onClick={() => setCreating(false)}>
              Cancel
            </Button>
            <Button disabled={!name || busy} onClick={create}>
              {busy && <Loader2 className="h-4 w-4 animate-spin" />}
              Create
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function StoreCard({
  store,
  onDelete,
}: {
  store: VectorStoreOut;
  onDelete: () => void;
}) {
  const [vsfs, setVsfs] = useState<VectorStoreFileOut[]>([]);
  const [files, setFiles] = useState<FileOut[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    const [v, f] = await Promise.all([api.listVsf(store.id), api.listFiles()]);
    setVsfs(v);
    setFiles(f);
  }, [store.id]);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, 4000);
    return () => clearInterval(id);
  }, [refresh]);

  const fileNameById = useMemo(
    () => new Map(files.map((f) => [f.id, f.filename])),
    [files],
  );

  const totalPending = vsfs.reduce(
    (acc, v) => acc + (v.pending_chunk_count ?? 0),
    0,
  );

  return (
    <Card className="flex flex-col p-3">
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{store.name}</div>
          <div className="mt-1 flex items-center gap-2 text-[11px] text-muted-foreground">
            <span className="font-mono">{shortId(store.id)}</span>
            <span>·</span>
            <span>{store.embedding_dim}-d</span>
            <span>·</span>
            <span>{vsfs.length} attached</span>
          </div>
        </div>
        <Button
          variant="ghost"
          size="icon"
          className="text-muted-foreground hover:text-destructive"
          onClick={onDelete}
        >
          <Trash2 className="h-4 w-4" />
        </Button>
      </div>

      {totalPending > 0 && (
        <div className="mt-3 rounded-md bg-warning/10 px-2 py-1 text-[11px] text-warning">
          {totalPending} chunks pending embedding
        </div>
      )}

      <div className="mt-3 max-h-48 space-y-1 overflow-y-auto pr-1 scrollbar-thin">
        {vsfs.length === 0 && (
          <div className="py-3 text-center text-xs text-muted-foreground">
            No files attached.
          </div>
        )}
        {vsfs.map((v) => (
          <div
            key={v.id}
            className="flex items-center gap-2 rounded-md border bg-background p-2"
          >
            <div className="min-w-0 flex-1">
              <div className="truncate text-xs">
                {fileNameById.get(v.file_id) ?? shortId(v.file_id)}
              </div>
              <div className="mt-0.5 flex flex-wrap items-center gap-1 font-mono text-[10px] text-muted-foreground">
                {Object.entries(v.attributes).map(([k, val]) => (
                  <Badge key={k} variant="outline" className="px-1 py-0">
                    {k}={String(val)}
                  </Badge>
                ))}
                {v.error && (
                  <span className="text-destructive">{v.error}</span>
                )}
              </div>
            </div>
            <StatusBadge status={v.status} />
            <Button
              variant="ghost"
              size="icon"
              className="h-7 w-7"
              onClick={() => setEditingId(v.id)}
            >
              <Pencil className="h-3.5 w-3.5" />
            </Button>
          </div>
        ))}
      </div>

      {editingId && (
        <EditAttributesDialog
          vsf={vsfs.find((v) => v.id === editingId)!}
          storeId={store.id}
          onClose={(changed) => {
            setEditingId(null);
            if (changed) refresh();
          }}
        />
      )}
    </Card>
  );
}

function EditAttributesDialog({
  vsf,
  storeId,
  onClose,
}: {
  vsf: VectorStoreFileOut;
  storeId: string;
  onClose: (changed: boolean) => void;
}) {
  const [text, setText] = useState(JSON.stringify(vsf.attributes, null, 2));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const attrs = JSON.parse(text);
      await api.updateVsfAttributes(storeId, vsf.id, attrs);
      onClose(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog open onOpenChange={() => onClose(false)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Edit attributes</DialogTitle>
          <DialogDescription>
            Attribute updates are O(1) — chunks are not rewritten.
          </DialogDescription>
        </DialogHeader>
        <Textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={6}
          className="font-mono text-xs"
        />
        {error && (
          <div className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
            {error}
          </div>
        )}
        <DialogFooter>
          <Button variant="ghost" onClick={() => onClose(false)}>
            Cancel
          </Button>
          <Button onClick={save} disabled={busy}>
            {busy && <Loader2 className="h-4 w-4 animate-spin" />}
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
