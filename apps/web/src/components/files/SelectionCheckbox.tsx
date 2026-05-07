import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

type Props = {
  checked: boolean;
  /** True when any sibling row is selected — keep the box visible at full
   *  opacity even when not hovered, so the user can see what's selected. */
  alwaysVisible: boolean;
  onChange: (checked: boolean) => void;
  ariaLabel?: string;
};

/**
 * Tiny custom checkbox used in file/folder rows. Avoids dragging in a full
 * shadcn Checkbox primitive (which is also Radix-based and would add a dep)
 * — three lines of state and one icon does the job.
 *
 * Stops propagation on click so toggling selection doesn't ALSO trigger the
 * row's link/navigation behaviour.
 */
export function SelectionCheckbox({
  checked,
  alwaysVisible,
  onChange,
  ariaLabel,
}: Props) {
  return (
    <button
      type="button"
      role="checkbox"
      aria-checked={checked}
      aria-label={ariaLabel}
      onClick={(e) => {
        e.preventDefault();
        e.stopPropagation();
        onChange(!checked);
      }}
      className={cn(
        "flex size-4 flex-shrink-0 items-center justify-center rounded border transition-all",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        checked
          ? "border-primary bg-primary text-primary-foreground"
          : "border-border bg-background hover:border-primary/50",
        // When some sibling is selected, every checkbox stays visible.
        // Otherwise this checkbox is hidden by default and shows on row hover
        // (the parent <row> sets up the `group-hover:opacity-100` rule).
        alwaysVisible || checked
          ? "opacity-100"
          : "opacity-0 group-hover:opacity-100",
      )}
    >
      {checked && <Check className="size-3" strokeWidth={3} />}
    </button>
  );
}
