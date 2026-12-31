import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { CircleAlert, CircleHelp } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

/** A question mark that explains something on hover, focus or tap. `important` shows an exclamation mark. */
export function HelpTooltip({ label, text, important = false }: { label: string; text: string; important?: boolean }) {
  const Icon = important ? CircleAlert : CircleHelp;
  const [open, setOpen] = useState(false);
  return (
    <Tooltip open={open} onOpenChange={setOpen} delayDuration={200}>
      <TooltipTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className={cn("size-6 shrink-0", important ? "text-warning" : "text-muted-foreground")}
          aria-label={label}
          onClick={(event) => {
            // A click closes a tooltip by default, and a phone has no hover.
            event.preventDefault();
            setOpen(true);
          }}
        >
          <Icon className="size-3.5" aria-hidden="true" />
        </Button>
      </TooltipTrigger>
      <TooltipPrimitive.Portal>
        <TooltipContent collisionPadding={12} className="max-w-64 leading-relaxed">
          {text}
        </TooltipContent>
      </TooltipPrimitive.Portal>
    </Tooltip>
  );
}
