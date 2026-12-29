import { ChevronRight, FileText, Folder as FolderIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { SelectionCheckbox } from "@/components/files/SelectionCheckbox";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  useCreateGoogleDriveSources,
  useForgetGoogleDriveFolders,
  useGoogleDriveFolders,
  useReconnectConnectedSource,
} from "@/hooks/useConnectedSources";
import {
  api,
  type ConnectedSource,
  type GoogleDriveFolder,
  type GoogleDriveLocation,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import {
  googleDriveConsentError,
  listenForGoogleDriveConsent,
  openGoogleDriveConsent,
} from "@/lib/googleDriveConsent";

// Matches the API's limit per request.
const MAX_SELECTED = 25;

const LOCATIONS: { value: GoogleDriveLocation; label: string }[] = [
  { value: "my_drive", label: "My Drive" },
  { value: "shared_with_me", label: "Shared with me" },
  { value: "shared_drives", label: "Shared drives" },
];

type Phase =
  | { kind: "consent"; error: string | null }
  | { kind: "browse" }
  | { kind: "reconnecting" };

/** Start Google Drive consent from a click handler (popups must open on a
 *  user gesture), then show the browser while the popup is in progress. */
export function startGoogleDriveConsent(projectId: string): boolean {
  return openGoogleDriveConsent(api.connectedSources.googleDriveConnectUrl(projectId));
}

export function GoogleDriveFolderBrowser({
  projectId,
  projectUuid,
  open,
  popupBlocked,
  reconnect,
  onOpenChange,
  onConnected,
  onReconnected,
}: {
  /** Project reference used in URLs (ID or slug). */
  projectId: string;
  /** Project ID the consent popup reports back with. */
  projectUuid: string | undefined;
  open: boolean;
  popupBlocked: boolean;
  /** A folder to continue with new access. No folder is chosen then. */
  reconnect: ConnectedSource | null;
  onOpenChange: (open: boolean) => void;
  onConnected: (count: number) => void;
  onReconnected: () => void;
}) {
  const [phase, setPhase] = useState<Phase>({ kind: "consent", error: null });
  const [location, setLocation] = useState<GoogleDriveLocation>("my_drive");
  const [path, setPath] = useState<GoogleDriveFolder[]>([]);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Map<string, string>>(new Map());
  const createSources = useCreateGoogleDriveSources(projectId);
  const reconnectSource = useReconnectConnectedSource(projectId);
  const isPending = createSources.isPending || reconnectSource.isPending;
  const forgetFolders = useForgetGoogleDriveFolders(projectId);
  // Drive access this window holds but has not used, and whether a Google window
  // it opened may still grant some.
  const unusedGrant = useRef(false);
  const awaitingGrant = useRef(false);
  // The Google window can report twice, but one approval reconnects only once.
  const reconnectSent = useRef(false);

  // Closing without connecting ends the access at Google. If this fails, the
  // access is still unusable in Tride after 20 minutes.
  useEffect(() => {
    if (!open) return;
    const release = () => {
      if (!unusedGrant.current) return;
      unusedGrant.current = false;
      api.connectedSources.cancelGoogleDriveGrant(projectId).catch(() => undefined);
    };
    window.addEventListener("pagehide", release);
    return () => {
      window.removeEventListener("pagehide", release);
      release();
    };
  }, [open, projectId]);

  useEffect(() => {
    if (!open) return;
    setPhase({
      kind: "consent",
      error: popupBlocked ? "Your browser blocked the Google window. Allow popups and try again." : null,
    });
    setLocation("my_drive");
    setPath([]);
    setSearch("");
    setQuery("");
    setSelected(new Map());
    awaitingGrant.current = !popupBlocked;
    reconnectSent.current = false;
  }, [open, popupBlocked]);

  // Keeps listening after closing, because the Google window may still be open.
  useEffect(() => {
    if (!projectUuid) return;
    return listenForGoogleDriveConsent(projectUuid, (result) => {
      const awaited = awaitingGrant.current;
      awaitingGrant.current = false;
      if (!open) {
        if (awaited && result.status === "connected") {
          api.connectedSources.cancelGoogleDriveGrant(projectId).catch(() => undefined);
        }
        return;
      }
      if (reconnectSent.current) return;
      if (result.status === "connected") {
        unusedGrant.current = true;
        // It may be another Google account than last time.
        forgetFolders();
        if (reconnect) {
          setPhase({ kind: "reconnecting" });
          reconnectSent.current = true;
          unusedGrant.current = false;
          reconnectSource.mutate(reconnect.id, {
            onSuccess: () => {
              onReconnected();
              onOpenChange(false);
            },
            onError: (err) => {
              reconnectSent.current = false;
              unusedGrant.current = true;
              setPhase({ kind: "consent", error: err.detail() });
            },
          });
          return;
        }
      }
      setPhase(
        result.status === "connected"
          ? { kind: "browse" }
          : { kind: "consent", error: googleDriveConsentError(result.reason) },
      );
    });
  }, [
    open,
    projectId,
    projectUuid,
    forgetFolders,
    reconnect,
    reconnectSource.mutate,
    onReconnected,
    onOpenChange,
  ]);

  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  const parent = path.at(-1) ?? null;

  // Selection belongs to the view: opening a folder, going up, switching tabs
  // or searching starts a fresh selection, so a folder and its parent are
  // never both picked by accident.
  useEffect(() => {
    setSelected(new Map());
  }, [location, parent?.id, query]);
  const folders = useGoogleDriveFolders(
    projectId,
    query ? { location, q: query } : { location, parentId: parent?.id ?? null },
    open && phase.kind === "browse",
  );

  useEffect(() => {
    if (folders.error?.status === 401) {
      unusedGrant.current = false;
      setPhase({ kind: "consent", error: "Google Drive access expired. Connect again." });
    }
  }, [folders.error]);

  const rows = useMemo(
    () => folders.data?.pages.flatMap((page) => page.folders) ?? [],
    [folders.data],
  );

  const toggle = (folder: GoogleDriveFolder) =>
    setSelected((current) => {
      const next = new Map(current);
      if (next.has(folder.id)) next.delete(folder.id);
      else if (next.size < MAX_SELECTED) next.set(folder.id, folder.name);
      return next;
    });

  // With nothing ticked inside a folder, Connect takes the folder being viewed.
  const currentFolder = !query && selected.size === 0 ? parent : null;
  const toConnect = currentFolder
    ? [{ id: currentFolder.id, name: currentFolder.name }]
    : [...selected].map(([id, name]) => ({ id, name }));

  const connect = () => {
    // The access is in use from here, also if this page goes away meanwhile.
    unusedGrant.current = false;
    createSources.mutate(
      { folders: toConnect },
      {
        onSuccess: (created) => {
          onConnected(created.length);
          onOpenChange(false);
        },
        onError: () => {
          unusedGrant.current = true;
        },
      },
    );
  };

  const retryConsent = () => {
    const opened = startGoogleDriveConsent(projectId);
    awaitingGrant.current = opened;
    setPhase({
      kind: "consent",
      error: opened ? null : "Your browser blocked the Google window. Allow popups and try again.",
    });
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !isPending && onOpenChange(next)}>
      <DialogContent className="flex max-h-[85vh] flex-col sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>
            {reconnect ? `Reconnect ${reconnect.display_name}` : "Connect Google Drive folders"}
          </DialogTitle>
          <DialogDescription>
            {reconnect
              ? "Allow read-only access in the window that opened. Use an account that can open this folder. Its files and notes stay."
              : phase.kind === "consent"
                ? "Allow read-only access to your Google Drive in the window that opened."
                : "Choose the folders to sync into this project. Everyone in the project will be able to read everything in them, including files added later."}
          </DialogDescription>
        </DialogHeader>

        {phase.kind === "reconnecting" ? (
          <p className="py-2 text-sm text-muted-foreground">Reconnecting…</p>
        ) : phase.kind === "consent" ? (
          <div className="space-y-3 py-2">
            {phase.error ? (
              <p role="alert" className="text-sm text-destructive">
                {phase.error}
              </p>
            ) : (
              <p className="text-sm text-muted-foreground">Waiting for Google…</p>
            )}
            <Button type="button" variant="outline" size="sm" onClick={retryConsent}>
              {phase.error ? "Try again" : "Open the Google window again"}
            </Button>
          </div>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col gap-3">
            <Input
              type="search"
              placeholder="Search folders by name"
              aria-label="Search folders by name"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            {!query && (
              <Tabs
                value={location}
                onValueChange={(value) => {
                  setLocation(value as GoogleDriveLocation);
                  setPath([]);
                }}
              >
                <TabsList>
                  {LOCATIONS.map((l) => (
                    <TabsTrigger key={l.value} value={l.value}>
                      {l.label}
                    </TabsTrigger>
                  ))}
                </TabsList>
              </Tabs>
            )}
            <nav aria-label="Folder path" className="flex min-w-0 flex-wrap items-center gap-1 text-sm">
              {query ? (
                <span className="text-muted-foreground">Folders matching "{query}"</span>
              ) : (
                <>
                  <Crumb
                    label={LOCATIONS.find((l) => l.value === location)?.label ?? ""}
                    active={path.length === 0}
                    onClick={() => setPath([])}
                  />
                  {path.map((folder, index) => (
                    <span key={folder.id} className="contents">
                      <ChevronRight className="size-3.5 shrink-0 text-muted-foreground" />
                      <Crumb
                        label={folder.name}
                        active={index === path.length - 1}
                        onClick={() => setPath(path.slice(0, index + 1))}
                      />
                    </span>
                  ))}
                </>
              )}
            </nav>


            <div className="min-h-48 flex-1 overflow-y-auto rounded-md border">
              {folders.isLoading ? (
                <p className="p-3 text-sm text-muted-foreground">Loading folders…</p>
              ) : folders.isError && folders.error.status !== 401 ? (
                <p role="alert" className="p-3 text-sm text-destructive">
                  {folders.error.detail()}
                </p>
              ) : rows.length === 0 ? (
                <p className="p-3 text-sm text-muted-foreground">
                  {query ? "No folders match." : "This folder is empty."}
                </p>
              ) : (
                <ul>
                  {rows.map((entry) =>
                    entry.is_folder ? (
                      <BrowserFolderRow
                        key={entry.id}
                        folder={entry}
                        checked={selected.has(entry.id)}
                        selectable={selected.has(entry.id) || selected.size < MAX_SELECTED}
                        onToggle={() => toggle(entry)}
                        onOpen={() => {
                          setSearch("");
                          setQuery("");
                          setPath(query ? [entry] : [...path, entry]);
                        }}
                      />
                    ) : (
                      <BrowserFileRow key={entry.id} file={entry} />
                    ),
                  )}
                </ul>
              )}
              {folders.hasNextPage && (
                <div className="border-t p-2">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="w-full"
                    disabled={folders.isFetchingNextPage}
                    onClick={() => folders.fetchNextPage()}
                  >
                    {folders.isFetchingNextPage ? "Loading…" : "Show more folders"}
                  </Button>
                </div>
              )}
            </div>
            {createSources.isError && (
              <p role="alert" className="text-sm text-destructive">
                {createSources.error.detail()}
              </p>
            )}
          </div>
        )}

        <DialogFooter className="mt-2 items-center gap-2 sm:justify-between">
          <span className="text-xs text-muted-foreground">
            {phase.kind === "browse" &&
              (currentFolder
                ? `Connects ${currentFolder.name}`
                : selected.size === 0
                  ? "No folders selected"
                  : `${selected.size} selected${selected.size >= MAX_SELECTED ? " (maximum)" : ""}`)}
          </span>
          <div className="flex gap-2">
            <Button
              type="button"
              variant="ghost"
              disabled={isPending}
              onClick={() => onOpenChange(false)}
            >
              Cancel
            </Button>
            {phase.kind === "browse" && (
              <Button
                type="button"
                disabled={toConnect.length === 0 || createSources.isPending}
                onClick={connect}
              >
                {createSources.isPending
                  ? "Connecting…"
                  : currentFolder
                    ? "Connect this folder"
                    : selected.size > 1
                      ? `Connect ${selected.size} folders`
                      : "Connect folder"}
              </Button>
            )}
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// Row and breadcrumb styles follow the Context page (ProjectFilesTab). Checkboxes
// stay visible because choosing folders is the point of this dialog.

function BrowserFolderRow({
  folder,
  checked,
  selectable,
  onToggle,
  onOpen,
}: {
  folder: GoogleDriveFolder;
  checked: boolean;
  selectable: boolean;
  onToggle: () => void;
  onOpen: () => void;
}) {
  return (
    <li className="group flex items-center gap-3 border-b border-border px-4 py-2.5 transition-colors last:border-b-0 hover:bg-muted/30">
      <span className={cn(!selectable && "pointer-events-none opacity-40")}>
        <SelectionCheckbox
          checked={checked}
          alwaysVisible
          ariaLabel={`Select ${folder.name}`}
          onChange={onToggle}
        />
      </span>
      <div
        role="button"
        tabIndex={0}
        title={`Open ${folder.name}`}
        onClick={onOpen}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            onOpen();
          }
        }}
        className="flex min-w-0 flex-1 cursor-pointer items-center gap-3"
      >
        <div className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
          <FolderIcon className="size-4" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{folder.name}</div>
          <div className="mt-0.5 truncate text-xs text-muted-foreground">
            {folder.shared_drive ? "Shared drive" : "Folder"}
          </div>
        </div>
      </div>
    </li>
  );
}

function BrowserFileRow({ file }: { file: GoogleDriveFolder }) {
  // Files are listed so the folder is recognisable. Only folders connect.
  return (
    <li className="flex items-center gap-3 border-b border-border px-4 py-2.5 text-muted-foreground last:border-b-0">
      <span className="size-4 shrink-0" aria-hidden="true" />
      <div className="flex size-9 shrink-0 items-center justify-center rounded-md bg-muted/60">
        <FileText className="size-4" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm">{file.name}</div>
        <div className="mt-0.5 text-xs">File, synced with its folder</div>
      </div>
    </li>
  );
}

function Crumb({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  if (active) {
    return (
      <span className="truncate text-foreground" aria-current="page">
        {label}
      </span>
    );
  }
  return (
    <button
      type="button"
      onClick={onClick}
      className="truncate text-muted-foreground hover:text-foreground focus-visible:outline-hidden focus-visible:underline"
    >
      {label}
    </button>
  );
}
