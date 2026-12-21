import { useEffect } from "react";
import { useSearchParams } from "react-router-dom";

import { Card } from "@/components/ui/card";
import {
  googleDriveConsentError,
  reportGoogleDriveConsent,
} from "@/lib/googleDriveConsent";

/** Landing page of the Google Drive consent popup. Reports the outcome to the
 *  project settings page and closes the popup. */
export function GoogleDriveConnectDonePage() {
  const [params] = useSearchParams();
  const connected = params.get("status") === "connected";
  const reason = params.get("reason");

  useEffect(() => {
    reportGoogleDriveConsent({
      project: params.get("project"),
      status: connected ? "connected" : "error",
      reason,
    });
    const timer = window.setTimeout(() => window.close(), 300);
    return () => window.clearTimeout(timer);
  }, [connected, params, reason]);

  return (
    <div className="flex min-h-screen items-center justify-center bg-background p-6">
      <Card className="w-full max-w-sm p-6">
        <h1 className="text-base font-semibold">
          {connected ? "Google Drive is connected" : "Google Drive was not connected"}
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {connected
            ? "Choose folders in Tride. You can close this window."
            : `${googleDriveConsentError(reason)} You can close this window.`}
        </p>
      </Card>
    </div>
  );
}
