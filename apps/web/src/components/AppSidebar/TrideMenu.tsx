import { BookOpen } from "lucide-react";
import { RailTooltip } from "@/components/AppSidebar/RailTooltip";
import { TrideLogo } from "@/components/TrideLogo";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";

/** Product links live here. Account actions live in the project menu. */
export function TrideMenu({ collapsed = false }: { collapsed?: boolean }) {
  const trigger = (
    <DropdownMenuTrigger asChild>
      <Button variant="ghost" size="icon" className="size-8" aria-label="Tride menu" title={collapsed ? undefined : "Tride menu"}>
        <TrideLogo className="size-5" />
      </Button>
    </DropdownMenuTrigger>
  );
  return (
    <div className={collapsed ? undefined : "p-3"}>
      <DropdownMenu>
        {collapsed ? <RailTooltip label="Tride menu">{trigger}</RailTooltip> : trigger}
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
