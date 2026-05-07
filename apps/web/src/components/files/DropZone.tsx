import { Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import { cn } from "@/lib/utils";

type Props = {
  /** Callback when files are dropped. Receives the raw DataTransfer so the
   *  caller can choose to walk folder structure via `webkitGetAsEntry()`. */
  onDrop: (data: DataTransfer) => void;
  disabled?: boolean;
  children: ReactNode;
};

/**
 * Drop overlay wrapping any content. Shows a primary-tinted overlay when the
 * user drags files over the page, and pipes the drop event back to the
 * caller. Tracks `dragenter`/`dragleave` with a counter so nested children
 * don't collapse the highlight when the cursor passes over them.
 */
export function DropZone({ onDrop, disabled, children }: Props) {
  const [hovering, setHovering] = useState(false);
  const counter = useRef(0);

  const onDragEnter = useCallback(
    (e: React.DragEvent) => {
      if (disabled) return;
      // Only react to drags carrying files (not text selections).
      if (!e.dataTransfer.types.includes("Files")) return;
      e.preventDefault();
      counter.current += 1;
      setHovering(true);
    },
    [disabled],
  );

  const onDragOver = useCallback(
    (e: React.DragEvent) => {
      if (disabled) return;
      if (!e.dataTransfer.types.includes("Files")) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";
    },
    [disabled],
  );

  const onDragLeave = useCallback(() => {
    counter.current = Math.max(0, counter.current - 1);
    if (counter.current === 0) setHovering(false);
  }, []);

  const onDropEvt = useCallback(
    (e: React.DragEvent) => {
      if (disabled) return;
      e.preventDefault();
      counter.current = 0;
      setHovering(false);
      onDrop(e.dataTransfer);
    },
    [disabled, onDrop],
  );

  // Reset on unmount in case a drag is cancelled with the page.
  useEffect(() => () => setHovering(false), []);

  return (
    <div
      onDragEnter={onDragEnter}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDropEvt}
      className="relative h-full"
    >
      {children}
      {hovering && (
        <div
          className={cn(
            "pointer-events-none absolute inset-0 flex items-center justify-center rounded-lg",
            "border-2 border-dashed border-primary/60 bg-primary/5 backdrop-blur-[1px]",
          )}
        >
          <div className="flex items-center gap-2 rounded-md bg-background px-4 py-3 text-sm font-medium text-foreground shadow-md">
            <Upload className="size-4 text-primary" />
            Drop files or folders here to upload
          </div>
        </div>
      )}
    </div>
  );
}
