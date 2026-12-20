import { useState } from "react";
import { cn } from "@/lib/utils";

export function Avatar({url, name, className}: {url?: string | null; name: string; className?: string}) {
  const [failed, setFailed] = useState<string | null>(null);
  return <span aria-hidden="true" className={cn('inline-flex size-8 shrink-0 items-center justify-center overflow-hidden rounded-md bg-muted text-sm font-medium text-muted-foreground', className)}>
    {url && failed !== url ? <img src={url} alt="" className="size-full object-cover" loading="lazy" onError={() => setFailed(url)} /> : Array.from(name.trim())[0]?.toUpperCase() || '?'}
  </span>;
}
