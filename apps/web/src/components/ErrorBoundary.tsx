import { Component, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@/components/ui/empty";

/** Shown instead of a page that crashed. A reload also fetches the current version of the
 *  app, which fixes a page left open during an update. */
export function PageError() {
  return (
    <div className="flex h-full min-h-64 flex-1 items-center justify-center p-6" role="alert">
      <Empty>
        <EmptyHeader>
          <EmptyTitle>This page could not be shown</EmptyTitle>
          <EmptyDescription>
            Something went wrong in Tride. Your saved work is safe. Reload the page to try again.
          </EmptyDescription>
        </EmptyHeader>
        <EmptyContent className="flex-row justify-center">
          <Button size="sm" onClick={() => window.location.reload()}>
            Reload page
          </Button>
          <Button asChild size="sm" variant="outline">
            {/* A full load, so nothing from the crashed page is kept. */}
            <a href="/projects">All projects</a>
          </Button>
        </EmptyContent>
      </Empty>
    </div>
  );
}

/** Keeps the rest of the app usable when one page crashes. A new `resetKey` tries again. */
export class ErrorBoundary extends Component<
  { resetKey: string; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidUpdate(previous: { resetKey: string }) {
    if (this.state.failed && previous.resetKey !== this.props.resetKey) {
      this.setState({ failed: false });
    }
  }

  render() {
    return this.state.failed ? <PageError /> : this.props.children;
  }
}
