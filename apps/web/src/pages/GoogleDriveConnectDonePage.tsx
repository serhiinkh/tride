import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";

import { Card } from "@/components/ui/card";
import {
  GOOGLE_GROUPS,
  googleDriveConsentError,
  googleGroupsConsentError,
  reportGoogleDriveConsent,
} from "@/lib/googleDriveConsent";

/** Landing page of the Google Drive consent popup. Reports the outcome to the
 *  project settings page and closes the popup. */
export function GoogleDriveConnectDonePage() {
  const [params] = useSearchParams();
  const connected = params.get("status") === "connected";
  const reason = params.get("reason");
  const isGroups = params.get("for") === "groups";
  const app = isGroups ? "Google groups" : "Google Drive";
  const done = isGroups ? "Tride now reads who is in them." : "Choose folders in Tride.";
  const problem = isGroups ? googleGroupsConsentError(reason) : googleDriveConsentError(reason);

  useEffect(() => {
    reportGoogleDriveConsent({
      project: isGroups ? GOOGLE_GROUPS : params.get("project"),
      status: connected ? "connected" : "error",
      reason,
    });
    const timer = window.setTimeout(() => window.close(), 300);
    return () => window.clearTimeout(timer);
  }, [connected, isGroups, params, reason]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-sm p-6">
        <h1 className="text-base font-semibold">
          {`${app} ${isGroups ? (connected ? "are" : "were not") : connected ? "is" : "was not"} connected`}
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {connected ? done : problem} You can close this window.
        </p>
      </Card>
    </div>
  );
}
