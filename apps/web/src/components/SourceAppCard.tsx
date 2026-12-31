import { Children, type ReactNode } from "react";

import { Card } from "@/components/ui/card";

/** One app on the Sources page, with everything the project reads from it below. */
export function SourceAppCard({
  icon,
  name,
  description,
  problem,
  actions,
  children,
}: {
  icon: ReactNode;
  name: string;
  description: string;
  problem?: string | null;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <Card className="overflow-hidden p-0">
      <div className="flex flex-wrap items-center gap-3 p-4">
        {icon}
        <div className="min-w-40 flex-1">
          <h3 className="text-base font-semibold">{name}</h3>
          <p className="mt-0.5 text-xs text-muted-foreground [overflow-wrap:anywhere]">{description}</p>
          {problem && <p role="alert" className="mt-1 text-xs text-destructive">{problem}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-1">{actions}</div>
      </div>
      {Children.count(children) > 0 && <div className="mx-4 mb-4 rounded-lg border bg-muted/30">{children}</div>}
    </Card>
  );
}
