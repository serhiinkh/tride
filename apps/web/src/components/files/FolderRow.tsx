import { Folder as FolderIcon, MoreVertical, Pencil, Trash2 } from "lucide-react";
import type { MouseEvent as ReactMouseEvent } from "react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";
import { type Folder } from "@/lib/api";

type Props = {
  folder: Folder;
  /** Number of files in this folder's subtree, shown in the row meta. */
  childCount?: number;
  canModify: boolean;
  selected: boolean;
  /** Drive-style click on the row body — receives the event for shift/meta
   *  inspection upstream. */
  onRowClick: (event: ReactMouseEvent) => void;
  onRename: () => void;
  onDelete: () => void;
};

export function FolderRow({
  folder,
  childCount,
  canModify,
  selected,
  onRowClick,
  onRename,
  onDelete,
}: Props) {
  return (
    <div
      role="button"
      tabIndex={0}
      aria-pressed={selected}
      onClick={onRowClick}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onRowClick(e as unknown as ReactMouseEvent);
        }
      }}
      className={cn(
        "group flex cursor-pointer items-center gap-3 border-b border-border px-4 py-3 last:border-b-0 transition-colors",
        selected ? "bg-primary/10 hover:bg-primary/15" : "hover:bg-muted/30",
      )}
    >
      <div className="flex size-9 flex-shrink-0 items-center justify-center rounded-md bg-muted text-muted-foreground">
        <FolderIcon className="size-4" />
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{folder.name}</div>
        <div className="mt-0.5 text-xs text-muted-foreground">
          {childCount === undefined
            ? "Folder"
            : childCount === 0
              ? "Empty"
              : childCount === 1
                ? "1 file"
                : `${childCount} files`}
        </div>
      </div>

      {canModify && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              className="size-8 text-muted-foreground"
              aria-label="Folder actions"
              onClick={(e) => e.stopPropagation()}
            >
              <MoreVertical className="size-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-40">
            <DropdownMenuItem onSelect={onRename} className="gap-2">
              <Pencil className="size-3.5" /> Rename
            </DropdownMenuItem>
            <DropdownMenuItem
              onSelect={onDelete}
              className="gap-2 text-destructive focus:text-destructive"
            >
              <Trash2 className="size-3.5" /> Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}
