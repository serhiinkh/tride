import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export function FieldGroup({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("flex flex-col gap-6", className)} {...props} />;
}

export function Field({ className, ...props }: ComponentProps<"div">) {
  return <div role="group" className={cn("flex flex-col gap-2", className)} {...props} />;
}
