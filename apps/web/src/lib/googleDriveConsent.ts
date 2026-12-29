/**
 * Google Drive consent in a popup (SI-006).
 *
 * The popup opens on our own `/google-drive/connect` route, which forwards to
 * Google. Google returns to `/v1/connectors/google-drive/callback`, which
 * stores the Drive access in an HttpOnly cookie and lands the popup on
 * `/connectors/google-drive/done`. That page reports back on a
 * BroadcastChannel and closes itself.
 *
 * BroadcastChannel rather than `window.opener`: Google's pages set
 * Cross-Origin-Opener-Policy, which cuts the popup off from its opener. For
 * the same reason `popup.closed` can turn true while consent is still in
 * progress, so it is not treated as a cancellation.
 */

export const GOOGLE_DRIVE_CONSENT_CHANNEL = "tride-google-drive-consent";

export type GoogleDriveConsentResult = {
  project: string | null;
  status: "connected" | "error";
  reason: string | null;
};

export function openGoogleDriveConsent(connectUrl: string): boolean {
  const width = 520;
  const height = 680;
  const left = Math.max(0, window.screenX + (window.outerWidth - width) / 2);
  const top = Math.max(0, window.screenY + (window.outerHeight - height) / 2);
  const popup = window.open(
    connectUrl,
    "tride-google-drive",
    `popup,width=${width},height=${height},left=${left},top=${top}`,
  );
  return popup !== null;
}

/** Calls `onResult` when the popup for `projectId` reports back. Returns a
 *  function that stops listening. */
export function listenForGoogleDriveConsent(
  projectId: string,
  onResult: (result: GoogleDriveConsentResult) => void,
): () => void {
  const channel = new BroadcastChannel(GOOGLE_DRIVE_CONSENT_CHANNEL);
  channel.onmessage = (event: MessageEvent<GoogleDriveConsentResult>) => {
    if (event.data?.project === projectId || event.data?.project === null) {
      onResult(event.data);
    }
  };
  return () => channel.close();
}

export function reportGoogleDriveConsent(result: GoogleDriveConsentResult): void {
  const channel = new BroadcastChannel(GOOGLE_DRIVE_CONSENT_CHANNEL);
  channel.postMessage(result);
  channel.close();
}

const CONSENT_ERRORS: Record<string, string> = {
  cancelled: "Google Drive access was not granted.",
  denied: "Google refused the request.",
  invalid_state: "The connection request expired. Try again.",
  not_member: "You are no longer a member of this project.",
  exchange_failed: "Google Drive access could not be completed. Try again.",
  not_configured: "Google Drive is turned off. An administrator can turn it on.",
};

/** Stands for the project when an administrator connects Google Groups. */
export const GOOGLE_GROUPS = "google-groups";

const GROUPS_ERRORS: Record<string, string> = {
  cancelled: "Access to Google Groups was not granted.",
  not_admin: "Only administrators of Tride can connect Google Groups.",
  api_off: "The Admin SDK API is not enabled in your Google Cloud project.",
  no_group_access:
    "This Google account may not read groups, or the permission was left out. Use a Google Workspace administrator.",
  exchange_failed: "Google Groups could not be connected. Try again.",
};

export function googleGroupsConsentError(reason: string | null): string {
  return (reason && (GROUPS_ERRORS[reason] ?? CONSENT_ERRORS[reason])) || "Google Groups could not be connected.";
}

export function googleDriveConsentError(reason: string | null): string {
  return (reason && CONSENT_ERRORS[reason]) ?? "Google Drive could not be connected.";
}
