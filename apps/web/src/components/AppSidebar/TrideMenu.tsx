import { ChevronsUpDown } from "lucide-react";
import { TrideLogo } from "@/components/TrideLogo";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

/** Product links live here. Account actions live in the project menu. */
export function TrideMenu() {
  return (
    <div className="p-3">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" className="w-full justify-start gap-2 px-2" aria-label="Tride menu">
            <TrideLogo className="size-6" />
            <span className="flex-1 text-left font-semibold">Tride</span>
            <ChevronsUpDown aria-hidden="true" className="size-3.5 text-muted-foreground" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" side="top" className="w-56">
          <DropdownMenuItem asChild>
            <a href={__TRIDE_DOCS_URL__} target="_blank" rel="noreferrer">Documentation</a>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
