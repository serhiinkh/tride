import { Avatar } from "@/components/Avatar";
import { MoreVertical } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import { DeleteProjectDialog } from "@/components/DeleteProjectDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { Project } from "@/lib/api";

export function ProjectCard({ project }: { project: Project }) {
  const [deleteOpen, setDeleteOpen] = useState(false);
  const isOwner = project.your_role === "owner";

  return (
    <>
      <Card className="relative flex transition-colors hover:border-primary/50">
        <Link
          to={`/projects/${project.slug}`}
          aria-label={`Open ${project.name}`}
          className="flex min-h-32 min-w-0 flex-1 flex-col rounded-lg focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
        >
          <CardHeader className="gap-2 space-y-0 p-5 pr-14">
            <CardTitle className="flex items-start gap-2">
              <Avatar url={project.avatar_url} name={project.name} />
              <h3 className="line-clamp-2 break-words leading-snug" title={project.name}>
                {project.name}
              </h3>
            </CardTitle>
            {project.description && (
              <CardDescription className="line-clamp-2 break-words">
                {project.description}
              </CardDescription>
            )}
          </CardHeader>
          {project.your_role && (
            <CardFooter className="mt-auto px-5 pb-5 pt-0">
              <Badge variant="secondary">{isOwner ? "Owner" : "Member"}</Badge>
            </CardFooter>
          )}
        </Link>
        {isOwner && (
          <div className="absolute right-3 top-4">
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="ghost"
                  size="icon"
                  className="size-8"
                  aria-label={`Actions for ${project.name}`}
                >
                  <MoreVertical />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-40">
                <DropdownMenuGroup>
                  <DropdownMenuItem
                    onSelect={() => setDeleteOpen(true)}
                    className="gap-2 text-destructive focus:text-destructive"
                  >

                    Delete
                  </DropdownMenuItem>
                </DropdownMenuGroup>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        )}
      </Card>
      <DeleteProjectDialog
        project={project}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
      />
    </>
  );
}
