import { BookOpen, ExternalLink, LogOut, User as UserIcon } from "lucide-react";

import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useAuth, useLogout } from "@/hooks/useAuth";

const DOCS_URL = __TRIDE_DOCS_URL__;

/**
 * Pinned at the bottom of the sidebar: current user, theme switcher, sign out.
 * Replaces the old top-right header dropdown.
 */
export function UserMenu() {
  const { user } = useAuth();
  const logout = useLogout();

  if (!user) return null;

  return (
    <div className="p-3">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            className="w-full justify-start gap-2 px-2 font-normal"
          >
            <span className="flex h-7 w-7 flex-shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
              <UserIcon className="h-3.5 w-3.5" />
            </span>
            <span className="truncate text-sm">{user.email}</span>
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" side="top" className="w-64">
          <div className="px-2 py-1.5 text-xs text-muted-foreground">
            Signed in as
            <div className="mt-0.5 truncate font-medium text-foreground">
              {user.email}
            </div>
          </div>
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild className="gap-2">
            <a href={DOCS_URL} target="_blank" rel="noreferrer">
              <BookOpen className="h-4 w-4" />
              Documentation
              <ExternalLink className="ml-auto h-3.5 w-3.5 text-muted-foreground" />
            </a>
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <div className="px-2 pb-1.5 pt-1">
            <div className="mb-1 text-[11px] uppercase text-muted-foreground">
              Theme
            </div>
            <ThemeToggle />
          </div>
          <DropdownMenuSeparator />
          <DropdownMenuItem
            onSelect={() => logout.mutate()}
            disabled={logout.isPending}
            className="gap-2"
          >
            <LogOut className="h-4 w-4" />
            Sign out
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
