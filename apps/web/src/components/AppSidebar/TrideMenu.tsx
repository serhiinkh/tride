import { BookOpen } from "lucide-react";
import { TrideLogo } from "@/components/TrideLogo";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

/** Product links live here. Account actions live in the project menu. */
export function TrideMenu() {
  return (
    <div className="p-3">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon" className="size-8" aria-label="Tride menu" title="Tride menu">
            <TrideLogo className="size-5" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" side="top" className="w-56">
          <DropdownMenuItem asChild>
            <a href={__TRIDE_DOCS_URL__} target="_blank" rel="noreferrer">
              <BookOpen aria-hidden="true" className="size-4" />
              Documentation
            </a>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
