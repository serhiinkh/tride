import { MoreVertical, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { DeleteProjectDialog } from "@/components/DeleteProjectDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { Project } from "@/lib/api";
import { formatRelative } from "@/lib/utils";

export function ProjectCard({ project }: { project: Project }) {
  const [deleteOpen, setDeleteOpen] = useState(false);
  const isOwner = project.your_role === "owner";

  return (
    <>
      <Card className="flex flex-col p-5 hover:border-primary/50 transition-colors">
        <div className="flex items-start justify-between gap-2">
          <Link
            to={`/projects/${project.slug}`}
            className="flex-1 min-w-0 group"
          >
            <h3 className="text-base font-semibold tracking-tight group-hover:text-primary transition-colors truncate">
              {project.name}
            </h3>
          </Link>
          {isOwner && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="h-7 w-7 -mt-1 -mr-1 text-muted-foreground"
                  aria-label="Project actions"
                >
                  <MoreVertical className="h-4 w-4" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-40">
                <DropdownMenuItem
                  onSelect={() => setDeleteOpen(true)}
                  className="gap-2 text-destructive focus:text-destructive"
                >
                  <Trash2 className="h-4 w-4" />
                  Delete
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>

        <p className="mt-2 line-clamp-2 min-h-[2.5rem] text-sm text-muted-foreground">
          {project.description || (
            <span className="italic">No description</span>
          )}
        </p>

        <p className="mt-2 truncate font-mono text-xs text-muted-foreground">
          {project.slug}
        </p>

        <div className="mt-3 flex items-center justify-between">
          <span className="text-xs text-muted-foreground">
            Created {formatRelative(project.created_at)}
          </span>
          {project.your_role && (
            <Badge variant={isOwner ? "default" : "outline"} className="text-[10px]">
              {project.your_role}
            </Badge>
          )}
        </div>
      </Card>

      <DeleteProjectDialog
        project={project}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
      />
    </>
  );
}
