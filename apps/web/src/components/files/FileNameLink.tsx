import { Link } from "react-router-dom";

import type { ProjectFile } from "@/lib/api";

/** A file's name in a list, linking to its page. The row around it may select or
 *  drag, so the link keeps its own clicks and keys. */
export function FileNameLink({ projectId, file }: { projectId: string; file: ProjectFile }) {
  return (
    <div className="truncate text-sm font-medium">
      <Link
        to={`/projects/${projectId}/files/${file.id}`}
        draggable={false}
        className="underline-offset-4 hover:underline"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => event.stopPropagation()}
      >
        {file.filename}
      </Link>
    </div>
  );
}
