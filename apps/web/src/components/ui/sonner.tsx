import { Toaster as SonnerToaster, type ToasterProps } from "sonner";

import { useTheme } from "@/components/ThemeProvider";

/**
 * shadcn-styled wrapper around sonner's Toaster.
 *
 * Default sonner uses its own visual language (rounded pills, vivid greens
 * via `richColors`); this wrapper instead binds toasts to our CSS variables
 * (--popover, --border, --muted-foreground, etc.) so they look like the
 * Card / Dialog primitives the rest of the app uses.
 */
export function Toaster(props: ToasterProps) {
  const { resolvedTheme } = useTheme();
  return (
    <SonnerToaster
      position="top-right"
      // Bind sonner's palette to our active theme so the close button + base
      // colors switch with light/dark instead of falling back to its defaults.
      theme={resolvedTheme}
      closeButton
      toastOptions={{
        unstyled: false,
        classNames: {
          toast:
            "group toast group-[.toaster]:bg-popover group-[.toaster]:text-popover-foreground group-[.toaster]:border group-[.toaster]:border-border group-[.toaster]:shadow-lg group-[.toaster]:rounded-md",
          title: "text-sm font-medium",
          description: "group-[.toast]:text-muted-foreground text-xs",
          actionButton:
            "group-[.toast]:bg-primary group-[.toast]:text-primary-foreground group-[.toast]:rounded-md group-[.toast]:px-2.5 group-[.toast]:py-1 group-[.toast]:text-xs group-[.toast]:font-medium hover:group-[.toast]:opacity-90",
          cancelButton:
            "group-[.toast]:bg-muted group-[.toast]:text-muted-foreground",
          closeButton:
            "group-[.toast]:bg-popover group-[.toast]:border group-[.toast]:border-border group-[.toast]:text-muted-foreground hover:group-[.toast]:text-foreground",
          success: "group-[.toaster]:text-foreground",
          error:
            "group-[.toaster]:text-destructive group-[.toaster]:border-destructive/30",
          info: "group-[.toaster]:text-foreground",
        },
      }}
      {...props}
    />
  );
}
