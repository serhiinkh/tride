import { ChevronsUpDown } from "lucide-react";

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

  const name = user.name?.trim() || "Account";
  const initial = Array.from(user.name?.trim() || user.email)[0]?.toUpperCase() || "?";

  return (
    <div className="p-3">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            className="h-auto w-full justify-start gap-2 px-2 py-2 text-left font-normal"
            aria-label={`Account menu for ${user.name?.trim() || user.email}`}
          >
            <span aria-hidden="true" className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-sm font-medium text-muted-foreground">
              {initial}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-medium" title={name}>{name}</span>
              <span className="block truncate text-xs text-muted-foreground" title={user.email}>{user.email}</span>
            </span>
            <ChevronsUpDown aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" side="top" sideOffset={8} className="w-[calc(16rem-1.5rem)]">
          <div className="px-2 py-1.5 text-xs font-medium text-muted-foreground">
            Account
          </div>
          <DropdownMenuItem asChild className="gap-2">
            <a href={DOCS_URL} target="_blank" rel="noreferrer">
              Documentation
            </a>
          </DropdownMenuItem>
          <div className="px-2 pb-2 pt-3">
            <div className="mb-1.5 text-xs text-muted-foreground">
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
            {logout.isPending ? "Signing out…" : "Sign out"}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
