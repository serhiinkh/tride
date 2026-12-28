import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useCallback, useEffect, useState, useSyncExternalStore } from "react";

import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";
import { api, availability } from "@/lib/api";

const TRY_AGAIN_MS = 15_000;

/** Covers the app while Tride has no database. The app stays loaded below, so unsaved text
 *  is still there afterwards. */
export function UnavailableGuard({ children }: { children: ReactNode }) {
  const unavailable = useSyncExternalStore(availability.subscribe, availability.get);
  return (
    <>
      <div className="contents" inert={unavailable}>
        {children}
      </div>
      {unavailable && <UnavailablePage />}
    </>
  );
}

function UnavailablePage() {
  const queryClient = useQueryClient();
  const [isTrying, setIsTrying] = useState(false);

  const tryAgain = useCallback(async () => {
    setIsTrying(true);
    try {
      // Needs the database, but no session.
      await api.auth.registrationStatus();
      availability.set(false);
      await queryClient.invalidateQueries();
    } catch {
      // Still unavailable. The next attempt follows by itself.
    } finally {
      setIsTrying(false);
    }
  }, [queryClient]);

  useEffect(() => {
    const timer = window.setInterval(tryAgain, TRY_AGAIN_MS);
    return () => window.clearInterval(timer);
  }, [tryAgain]);

  return (
    <div
      role="alert"
      // Above dialogs, which open outside the app.
      className="pointer-events-auto fixed inset-0 z-[100] flex items-center justify-center bg-background p-6 text-foreground"
    >
      <Empty>
        <EmptyHeader>
          <EmptyTitle>Tride is not available right now</EmptyTitle>
          <EmptyDescription>
            Your data is safe. This page tries again by itself. If it takes longer, ask the person
            who runs Tride for you.
          </EmptyDescription>
        </EmptyHeader>
        <EmptyContent>
          <Button size="sm" disabled={isTrying} onClick={tryAgain}>
            {isTrying ? "Trying…" : "Try again"}
          </Button>
        </EmptyContent>
      </Empty>
    </div>
  );
}
