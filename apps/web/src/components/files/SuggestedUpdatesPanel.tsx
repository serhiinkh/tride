import { applyPatch, parsePatch } from "diff";
import {
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  FileText,
  Folder,
  GitPullRequest,
  Info,
  Loader2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import ReactDiffViewer, {
  DiffMethod,
  type ReactDiffViewerStylesOverride,
} from "react-diff-viewer-continued";
import { toast } from "sonner";

import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useFileText } from "@/hooks/useFiles";
import {
  useApplySuggestedUpdate,
  useSetSuggestedUpdateStatus,
  useSuggestedUpdates,
} from "@/hooks/useSuggestedUpdates";
import type { ProjectFile, SuggestedUpdate } from "@/lib/api";
import { cn, formatRelative } from "@/lib/utils";

type Props = {
  projectId: string;
  files: ProjectFile[];
};

export function SuggestedUpdatesPanel({ projectId, files }: Props) {
  const suggestedUpdates = useSuggestedUpdates(projectId, "open");
  const apply = useApplySuggestedUpdate(projectId);
  const setStatus = useSetSuggestedUpdateStatus(projectId);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [fileTreeOpen, setFileTreeOpen] = useState(true);

  const filesById = useMemo(
    () => new Map(files.map((file) => [file.id, file])),
    [files],
  );
  const openUpdates = suggestedUpdates.data ?? [];
  const updateTree = useMemo(
    () => buildSuggestedUpdateTree(openUpdates, filesById),
    [openUpdates, filesById],
  );
  const selectedUpdate =
    openUpdates.find((item) => item.id === selectedId) ?? openUpdates[0] ?? null;
  const selectedFile = selectedUpdate
    ? filesById.get(selectedUpdate.target_file_id)
    : undefined;
  const isBusy = apply.isPending || setStatus.isPending;

  useEffect(() => {
    if (openUpdates.length === 0) {
      setSelectedId(null);
      return;
    }
    if (!selectedId || !openUpdates.some((item) => item.id === selectedId)) {
      setSelectedId(openUpdates[0].id);
    }
  }, [openUpdates, selectedId]);

  if (suggestedUpdates.isLoading) {
    return <Card className="h-20 animate-pulse bg-muted/20" />;
  }
  if (suggestedUpdates.isError) {
    return (
      <Card className="p-4">
        <p className="text-sm text-destructive">
          Failed to load suggested updates: {suggestedUpdates.error.message}
        </p>
      </Card>
    );
  }
  if (openUpdates.length === 0) {
    return null;
  }

  const applyUpdate = (item: SuggestedUpdate) => {
    apply.mutate(item.id, {
      onSuccess: () => toast.success("Suggested update applied"),
      onError: (err) =>
        toast.error("Could not apply suggested update", {
          description: err.detail(),
        }),
    });
  };

  const dismissUpdate = (item: SuggestedUpdate) => {
    setStatus.mutate(
      { suggestedUpdateId: item.id, status: "dismissed" },
      {
        onSuccess: () => toast.success("Dismissed"),
        onError: (err) =>
          toast.error("Could not update suggested update", {
            description: err.detail(),
          }),
      },
    );
  };

  return (
    <Card className="overflow-hidden p-0">
      <Accordion type="single" collapsible defaultValue="suggested-updates">
        <AccordionItem value="suggested-updates" className="border-b-0">
          <AccordionTrigger className="px-4 py-3 hover:no-underline">
            <div className="flex min-w-0 items-center gap-3 text-left">
              <GitPullRequest className="size-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-foreground">
                  Suggested Updates
                </h2>
                <p className="text-xs text-muted-foreground">
                  {openUpdates.length} open {openUpdates.length === 1 ? "change" : "changes"}
                </p>
              </div>
            </div>

          </AccordionTrigger>
          <AccordionContent className="p-0">
            <div
              className={cn(
                "grid min-h-[30rem] min-w-0 border-t",
                fileTreeOpen
                  ? "lg:grid-cols-[19rem_minmax(0,1fr)]"
                  : "lg:grid-cols-[2.75rem_minmax(0,1fr)]",
              )}
            >
              <SuggestedUpdateList
                tree={updateTree}
                open={fileTreeOpen}
                onOpenChange={setFileTreeOpen}
                selectedId={selectedUpdate?.id ?? null}
                onSelect={setSelectedId}
              />
              {selectedUpdate && (
                <SuggestedUpdateReview
                  projectId={projectId}
                  item={selectedUpdate}
                  file={selectedFile}
                  isBusy={isBusy}
                  isApplying={
                    apply.isPending && apply.variables === selectedUpdate.id
                  }
                  onApply={applyUpdate}
                  onDismiss={dismissUpdate}
                />
              )}
            </div>
          </AccordionContent>
        </AccordionItem>
      </Accordion>
    </Card>
  );
}

function SuggestedUpdateList({
  tree,
  open,
  onOpenChange,
  selectedId,
  onSelect,
}: {
  tree: SuggestedUpdateTreeFolder;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const [collapsedFolders, setCollapsedFolders] = useState<Set<string>>(
    () => new Set(),
  );

  const toggleFolder = (folderPath: string) => {
    setCollapsedFolders((current) => {
      const next = new Set(current);
      if (next.has(folderPath)) {
        next.delete(folderPath);
      } else {
        next.add(folderPath);
      }
      return next;
    });
  };

  if (!open) {
    return (
      <aside className="flex min-w-0 items-center justify-between gap-2 border-b bg-muted/20 px-2 py-2 lg:flex-col lg:justify-start lg:border-b-0 lg:border-r">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Show files changed"
          onClick={() => onOpenChange(true)}
        >
          <ChevronRight className="size-4" />
        </Button>
        <span className="text-xs font-medium text-muted-foreground lg:[writing-mode:vertical-rl]">
          Files changed
        </span>
      </aside>
    );
  }

  return (
    <aside className="min-w-0 border-b bg-muted/20 lg:border-b-0 lg:border-r">
      <div className="flex items-center justify-between gap-2 border-b px-3 py-2">
        <div className="min-w-0">
          <p className="text-xs font-medium text-foreground">Files changed</p>
          <p className="text-xs text-muted-foreground">
            {tree.count} suggested {tree.count === 1 ? "update" : "updates"}
          </p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label="Hide files changed"
          onClick={() => onOpenChange(false)}
        >
          <ChevronLeft className="size-4" />
        </Button>
      </div>
      <ScrollArea className="max-h-72 lg:h-[30rem] lg:max-h-none">
        <ul
          role="tree"
          aria-label="File tree"
          className="flex min-w-0 list-none flex-col py-2"
        >
          {tree.children.map((node) => (
            <SuggestedUpdateTreeNode
              key={node.id}
              node={node}
              level={1}
              selectedId={selectedId}
              collapsedFolders={collapsedFolders}
              onToggleFolder={toggleFolder}
              onSelect={onSelect}
            />
          ))}
        </ul>
      </ScrollArea>
    </aside>
  );
}

function SuggestedUpdateTreeNode({
  node,
  level,
  selectedId,
  collapsedFolders,
  onToggleFolder,
  onSelect,
}: {
  node: SuggestedUpdateTreeNode;
  level: number;
  selectedId: string | null;
  collapsedFolders: Set<string>;
  onToggleFolder: (path: string) => void;
  onSelect: (id: string) => void;
}) {
  const paddingLeft = `${Math.max(0.5, level * 0.75)}rem`;

  if (node.type === "folder") {
    const collapsed = collapsedFolders.has(node.path);

    return (
      <li role="none" className="min-w-0">
        <button
          type="button"
          role="treeitem"
          aria-expanded={!collapsed}
          aria-level={level}
          className="flex h-8 w-full min-w-0 items-center gap-1.5 text-left text-sm text-muted-foreground hover:bg-background/70 hover:text-foreground"
          style={{ paddingLeft }}
          onClick={() => onToggleFolder(node.path)}
        >
          {collapsed ? (
            <ChevronRight className="size-3.5 shrink-0" />
          ) : (
            <ChevronDown className="size-3.5 shrink-0" />
          )}
          <Folder className="size-3.5 shrink-0" />
          <span className="truncate">{node.name}</span>
        </button>
        {!collapsed && (
          <ul
            role="group"
            aria-label={node.name}
            className="m-0 flex min-w-0 list-none flex-col p-0"
          >
            {node.children.map((child) => (
              <SuggestedUpdateTreeNode
                key={child.id}
                node={child}
                level={level + 1}
                selectedId={selectedId}
                collapsedFolders={collapsedFolders}
                onToggleFolder={onToggleFolder}
                onSelect={onSelect}
              />
            ))}
          </ul>
        )}
      </li>
    );
  }

  const selected = node.item.id === selectedId;

  return (
    <li role="none" className="min-w-0">
      <button
        type="button"
        role="treeitem"
        aria-level={level}
        aria-selected={selected}
        title={node.fullPath}
        onClick={() => onSelect(node.item.id)}
        className={cn(
          "flex h-8 w-full min-w-0 items-center gap-1.5 border-l-2 pr-3 text-left text-sm transition-colors",
          selected
            ? "border-primary bg-background text-foreground"
            : "border-transparent text-muted-foreground hover:bg-background/70 hover:text-foreground",
        )}
        style={{ paddingLeft }}
      >
        <FileText className="size-3.5 shrink-0" />
        <span className="truncate">{node.name}</span>
      </button>
    </li>
  );
}

function SuggestedUpdateReview({
  projectId,
  item,
  file,
  isBusy,
  isApplying,
  onApply,
  onDismiss,
}: {
  projectId: string;
  item: SuggestedUpdate;
  file: ProjectFile | undefined;
  isBusy: boolean;
  isApplying: boolean;
  onApply: (item: SuggestedUpdate) => void;
  onDismiss: (item: SuggestedUpdate) => void;
}) {
  const canApply = Boolean(item.patch);

  return (
    <section className="flex min-w-0 flex-col">
      <div className="flex flex-col gap-3 border-b px-4 py-3 xl:flex-row xl:items-start xl:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-sm font-semibold">{item.title}</h3>
            <Badge variant="outline">Open</Badge>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span className="inline-flex min-w-0 items-center gap-1">
              <FileText className="size-3.5 shrink-0" />
              <span className="truncate">
                {file?.filename ?? item.target_file_id}
              </span>
            </span>
            <span aria-hidden="true">·</span>
            <span>{formatRelative(item.created_at)}</span>
            <span aria-hidden="true">·</span>
            <ReasonForUpdate item={item} />
          </div>
        </div>

        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Button
            type="button"
            size="sm"
            className="h-8"
            disabled={!canApply || isBusy}
            onClick={() => onApply(item)}
          >
            {isApplying ? (
              <Loader2 data-icon="inline-start" className="animate-spin" />
            ) : (
              <Check data-icon="inline-start" />
            )}
            Apply
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8"
            disabled={isBusy}
            onClick={() => onDismiss(item)}
          >
            <X data-icon="inline-start" />
            Dismiss
          </Button>
        </div>
      </div>

      <SuggestedUpdateDiff projectId={projectId} item={item} file={file} />
    </section>
  );
}

function SuggestedUpdateDiff({
  projectId,
  item,
  file,
}: {
  projectId: string;
  item: SuggestedUpdate;
  file: ProjectFile | undefined;
}) {
  const text = useFileText(projectId, item.target_file_id, Boolean(item.patch));
  const isDarkTheme = useIsDarkTheme();

  if (!item.patch) {
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={file?.filename}>
        <p className="p-3 text-sm text-muted-foreground">
          This suggested update does not include a patch.
        </p>
      </div>
    );
  }

  if (text.isLoading) {
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={file?.filename}>
        <div className="flex h-64 items-center justify-center text-sm text-muted-foreground">
          <Loader2 className="mr-2 size-4 animate-spin" />
          Loading current file
        </div>
      </div>
    );
  }

  // Distinguish the three ways patch rendering can fall back to raw text:
  //   1. We never got the current file content (loading error or non-editable).
  //   2. The patch itself is malformed (parsePatch throws — e.g. a legacy
  //      record with no line numbers in @@). The patch text is unusable.
  //   3. The patch parses but does not apply against the current file
  //      (applyPatch returns false — usually because the file drifted since
  //      the patch was created).
  // Each case gets its own banner so the reviewer knows what went wrong.
  const currentContent = text.data?.content ?? null;
  type FallbackReason = "no_content" | "malformed_patch" | "stale_patch";
  let patched: string | null = null;
  let fallbackReason: FallbackReason | null = null;
  if (currentContent == null) {
    fallbackReason = "no_content";
  } else {
    try {
      parsePatch(item.patch);
    } catch (e) {
      console.warn(
        `[SuggestedUpdates] patch for ${item.id} is not a valid unified diff:`,
        (e as Error).message,
      );
      fallbackReason = "malformed_patch";
    }
    if (fallbackReason == null) {
      try {
        const result = applyPatch(currentContent, item.patch);
        if (result === false) {
          fallbackReason = "stale_patch";
        } else {
          patched = result;
        }
      } catch (e) {
        // parsePatch passed but applyPatch threw — treat as malformed.
        console.warn(
          `[SuggestedUpdates] patch for ${item.id} did not apply:`,
          (e as Error).message,
        );
        fallbackReason = "malformed_patch";
      }
    }
  }

  if (patched == null) {
    const banner =
      fallbackReason === "no_content"
        ? "Current file content is not available; showing raw patch."
        : fallbackReason === "malformed_patch"
          ? "Patch could not be parsed (likely a legacy or malformed record); showing raw patch."
          : "Patch was created against a different version of this file and no longer applies cleanly; showing raw patch.";
    return (
      <div className="min-w-0 flex-1 overflow-hidden" aria-label={file?.filename}>
        <div className="border-b bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
          {banner}
        </div>
        <pre className="max-h-[32rem] overflow-y-auto overflow-x-hidden whitespace-pre-wrap break-words p-3 text-xs leading-relaxed">
          {item.patch}
        </pre>
      </div>
    );
  }

  return (
    <div className="min-w-0 flex-1 overflow-hidden" aria-label={file?.filename}>
      <div className="max-h-[32rem] min-w-0 overflow-y-auto overflow-x-hidden text-xs [&_.diff-container]:max-w-full [&_pre]:whitespace-pre-wrap [&_pre]:break-words [&_table]:w-full [&_table]:table-fixed [&_td]:max-w-0">
        <ReactDiffViewer
          oldValue={currentContent ?? ""}
          newValue={patched ?? ""}
          splitView
          compareMethod={DiffMethod.LINES}
          showDiffOnly
          extraLinesSurroundingDiff={4}
          leftTitle="Current"
          rightTitle="Suggested"
          disableWorker
          useDarkTheme={isDarkTheme}
          styles={diffViewerStyles}
        />
      </div>
    </div>
  );
}

function ReasonForUpdate({ item }: { item: SuggestedUpdate }) {
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            className="inline-flex items-center gap-1 text-xs font-medium text-foreground underline-offset-4 hover:underline"
          >
            <Info className="size-3.5" />
            Reason for update
          </button>
        </TooltipTrigger>
        <TooltipContent
          side="bottom"
          align="start"
          className="max-w-[min(28rem,calc(100vw-2rem))] p-3"
        >
          <div className="flex flex-col gap-2">
            <div>
              <p className="font-medium text-popover-foreground">Problem</p>
              <p className="mt-1 leading-relaxed text-muted-foreground">
                {item.problem}
              </p>
            </div>
            {item.rationale && (
              <div>
                <p className="font-medium text-popover-foreground">Rationale</p>
                <p className="mt-1 leading-relaxed text-muted-foreground">
                  {item.rationale}
                </p>
              </div>
            )}
          </div>
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}

function useIsDarkTheme() {
  const [isDark, setIsDark] = useState(() =>
    typeof document === "undefined"
      ? false
      : document.documentElement.classList.contains("dark"),
  );

  useEffect(() => {
    if (typeof document === "undefined") return;

    const root = document.documentElement;
    const observer = new MutationObserver(() => {
      setIsDark(root.classList.contains("dark"));
    });

    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    setIsDark(root.classList.contains("dark"));

    return () => observer.disconnect();
  }, []);

  return isDark;
}

type SuggestedUpdateTreeFile = {
  type: "file";
  id: string;
  name: string;
  fullPath: string;
  item: SuggestedUpdate;
  file: ProjectFile | undefined;
};

type SuggestedUpdateTreeFolder = {
  type: "folder";
  id: string;
  name: string;
  path: string;
  count: number;
  children: SuggestedUpdateTreeNode[];
};

type SuggestedUpdateTreeNode = SuggestedUpdateTreeFolder | SuggestedUpdateTreeFile;

function buildSuggestedUpdateTree(
  updates: SuggestedUpdate[],
  filesById: Map<string, ProjectFile>,
) {
  const root: SuggestedUpdateTreeFolder = {
    type: "folder",
    id: "root",
    name: "root",
    path: "",
    count: updates.length,
    children: [],
  };

  for (const item of updates) {
    const file = filesById.get(item.target_file_id);
    const folderPath = file?.folder_display_path || file?.folder_path || "/";
    const folderSegments = folderPath
      .split("/")
      .map((segment) => segment.trim())
      .filter(Boolean);
    const filename = file?.filename ?? item.target_file_id;
    const fullPath =
      folderSegments.length > 0
        ? `${folderSegments.join("/")}/${filename}`
        : filename;

    let current = root;
    for (const segment of folderSegments) {
      const path = current.path ? `${current.path}/${segment}` : segment;
      let folder = current.children.find(
        (child): child is SuggestedUpdateTreeFolder =>
          child.type === "folder" && child.path === path,
      );
      if (!folder) {
        folder = {
          type: "folder",
          id: `folder:${path}`,
          name: segment,
          path,
          count: 0,
          children: [],
        };
        current.children.push(folder);
      }
      folder.count += 1;
      current = folder;
    }

    current.children.push({
      type: "file",
      id: `file:${item.id}`,
      name: filename,
      fullPath,
      item,
      file,
    });
  }

  sortSuggestedUpdateTree(root);
  return root;
}

function sortSuggestedUpdateTree(folder: SuggestedUpdateTreeFolder) {
  folder.children.sort((left, right) => {
    if (left.type !== right.type) {
      return left.type === "folder" ? -1 : 1;
    }
    return left.name.localeCompare(right.name);
  });

  for (const child of folder.children) {
    if (child.type === "folder") {
      sortSuggestedUpdateTree(child);
    }
  }
}

const diffViewerStyles: ReactDiffViewerStylesOverride = {
  variables: {
    light: {
      diffViewerBackground: "hsl(var(--background))",
      diffViewerColor: "hsl(var(--foreground))",
      diffViewerTitleBackground: "hsl(var(--muted))",
      diffViewerTitleColor: "hsl(var(--foreground))",
      diffViewerTitleBorderColor: "hsl(var(--border))",
      gutterBackground: "hsl(var(--muted))",
      gutterColor: "hsl(var(--muted-foreground))",
      addedBackground: "hsl(142 60% 94%)",
      addedColor: "hsl(var(--foreground))",
      removedBackground: "hsl(0 85% 96%)",
      removedColor: "hsl(var(--foreground))",
      wordAddedBackground: "hsl(142 60% 86%)",
      wordRemovedBackground: "hsl(0 85% 90%)",
    },
    dark: {
      diffViewerBackground: "hsl(var(--background))",
      diffViewerColor: "hsl(var(--foreground))",
      diffViewerTitleBackground: "hsl(var(--muted))",
      diffViewerTitleColor: "hsl(var(--foreground))",
      diffViewerTitleBorderColor: "hsl(var(--border))",
      gutterBackground: "hsl(var(--muted))",
      gutterColor: "hsl(var(--muted-foreground))",
      addedBackground: "hsl(142 45% 18%)",
      addedColor: "hsl(var(--foreground))",
      removedBackground: "hsl(0 55% 18%)",
      removedColor: "hsl(var(--foreground))",
      wordAddedBackground: "hsl(142 55% 28%)",
      wordRemovedBackground: "hsl(0 65% 28%)",
    },
  },
  diffContainer: {
    borderRadius: 0,
    borderWidth: 0,
    maxWidth: "100%",
    minWidth: 0,
    overflowX: "hidden",
    width: "100%",
    pre: {
      maxWidth: "100%",
      overflowWrap: "anywhere",
      whiteSpace: "pre-wrap",
      width: "auto",
    },
    fontFamily:
      'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
    fontSize: "12px",
  },
  splitView: {
    tableLayout: "fixed",
    width: "100%",
  },
  content: {
    maxWidth: 0,
    overflow: "hidden",
    width: "50%",
  },
  line: {
    minHeight: "1.5rem",
  },
  lineContent: {
    overflowWrap: "anywhere",
    wordBreak: "break-word",
    whiteSpace: "pre-wrap",
  },
  contentText: {
    lineHeight: "1.5rem",
    overflowWrap: "anywhere",
    wordBreak: "break-word",
    whiteSpace: "pre-wrap",
  },
  gutter: {
    minWidth: "3rem",
  },
  titleBlock: {
    fontWeight: 600,
  },
};

