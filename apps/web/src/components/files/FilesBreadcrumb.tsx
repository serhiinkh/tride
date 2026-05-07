import { ChevronRight } from "lucide-react";
import { Fragment } from "react";
import { Link } from "react-router-dom";

import { type Folder } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  projectId: string;
  /** All folders in the project; used to walk up the parent chain. */
  folders: Folder[];
  /** Current location: undefined for root, otherwise the folder being viewed. */
  currentFolder?: Folder;
};

/**
 * "Files / Acme / q1" with each segment a link back to its level. Root segment
 * always present; current segment rendered as plain text.
 */
export function FilesBreadcrumb({ projectId, folders, currentFolder }: Props) {
  const trail = currentFolder ? walkUp(currentFolder, folders) : [];

  return (
    <nav className="flex items-center gap-1 text-sm" aria-label="Folder breadcrumb">
      <Crumb
        to={`/projects/${projectId}/files`}
        active={!currentFolder}
        label="Files"
      />
      {trail.map((folder, i) => (
        <Fragment key={folder.id}>
          <ChevronRight className="size-3.5 flex-shrink-0 text-muted-foreground" />
          <Crumb
            to={`/projects/${projectId}/files/f/${folder.id}`}
            active={i === trail.length - 1}
            label={folder.name}
          />
        </Fragment>
      ))}
    </nav>
  );
}

function Crumb({ to, active, label }: { to: string; active: boolean; label: string }) {
  if (active) {
    return (
      <span className="truncate text-foreground" aria-current="page">
        {label}
      </span>
    );
  }
  return (
    <Link
      to={to}
      className={cn(
        "truncate text-muted-foreground hover:text-foreground",
        "focus-visible:outline-none focus-visible:underline",
      )}
    >
      {label}
    </Link>
  );
}

/**
 * Walk from a folder up to the root, returning the chain in root-to-leaf
 * order. `folders` is the full project's folder list (cached client-side).
 */
function walkUp(current: Folder, folders: Folder[]): Folder[] {
  const byId = new Map(folders.map((f) => [f.id, f]));
  const chain: Folder[] = [];
  let cursor: Folder | undefined = current;
  while (cursor) {
    chain.unshift(cursor);
    cursor = cursor.parent_folder_id
      ? byId.get(cursor.parent_folder_id)
      : undefined;
  }
  return chain;
}
