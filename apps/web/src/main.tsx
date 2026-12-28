import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router-dom";

import { App } from "@/App";
import { PageError } from "@/components/ErrorBoundary";
import { UnavailableGuard } from "@/components/Unavailable";
import { ThemeProvider } from "@/components/ThemeProvider";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { queryClient } from "@/lib/queryClient";
import "@/index.css";

// A data router, because blocking navigation on unsaved edits needs one.
const router = createBrowserRouter([
  {
    path: "*",
    // For crashes outside a page, such as in the sidebar. Pages have their own boundary.
    errorElement: (
      <div className="h-screen bg-background text-foreground">
        <PageError />
      </div>
    ),
    element: (
      <TooltipProvider delayDuration={200}>
        <UnavailableGuard>
          <App />
        </UnavailableGuard>
        <Toaster />
      </TooltipProvider>
    ),
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ThemeProvider>
  </StrictMode>,
);
