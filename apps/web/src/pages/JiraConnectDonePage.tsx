import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";

import { Card } from "@/components/ui/card";
import { jiraConsentError, reportJiraConsent } from "@/lib/jiraConsent";

/** Landing page of the Jira consent popup. Reports the outcome and closes the popup. */
export function JiraConnectDonePage() {
  const [params] = useSearchParams();
  const connected = params.get("status") === "connected";
  const reason = params.get("reason");

  useEffect(() => {
    reportJiraConsent({ status: connected ? "connected" : "error", reason });
    const timer = window.setTimeout(() => window.close(), 300);
    return () => window.clearTimeout(timer);
  }, [connected, reason]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-sm p-6">
        <h1 className="text-base font-semibold">{connected ? "Jira is connected" : "Jira was not connected"}</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {connected ? "" : `${jiraConsentError(reason)} `}You can close this window.
        </p>
      </Card>
    </div>
  );
}
