import { cn } from "@/lib/utils";

const WIDTHS = ["w-full", "w-11/12", "w-4/5", "w-full", "w-2/3"];

/** Lines with a moving light where a text is about to appear. `label` is for screen readers. */
export function TextLoader({ label, lines = 3, className }: { label: string; lines?: number; className?: string }) {
  return (
    <div role="status" className={cn("flex flex-col gap-2.5", className)}>
      <span className="sr-only">{label}</span>
      {Array.from({ length: lines }, (_, index) => (
        <span
          key={index}
          aria-hidden
          className={cn("line-shimmer h-3 rounded-full", index === lines - 1 ? "w-1/2" : WIDTHS[index % WIDTHS.length])}
        />
      ))}
    </div>
  );
}
