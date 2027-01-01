/**
 * Atlassian's consent page in a popup. It works like `googleDriveConsent.ts`: the popup ends on
 * `/connectors/jira/done`, which reports back on a BroadcastChannel and closes itself.
 */

const JIRA_CONSENT_CHANNEL = "tride-jira-consent";

export type JiraConsentResult = { status: "connected" | "error"; reason: string | null };

export function openJiraConsent(connectUrl: string): boolean {
  const width = 560;
  const height = 760;
  const left = Math.max(0, window.screenX + (window.outerWidth - width) / 2);
  const top = Math.max(0, window.screenY + (window.outerHeight - height) / 2);
  return (
    window.open(connectUrl, "tride-jira", `popup,width=${width},height=${height},left=${left},top=${top}`) !== null
  );
}

/** Returns a function that stops listening. */
export function listenForJiraConsent(onResult: (result: JiraConsentResult) => void): () => void {
  const channel = new BroadcastChannel(JIRA_CONSENT_CHANNEL);
  channel.onmessage = (event: MessageEvent<JiraConsentResult>) => onResult(event.data);
  return () => channel.close();
}

export function reportJiraConsent(result: JiraConsentResult): void {
  const channel = new BroadcastChannel(JIRA_CONSENT_CHANNEL);
  channel.postMessage(result);
  channel.close();
}

const CONSENT_ERRORS: Record<string, string> = {
  cancelled: "Access to Jira was not granted.",
  denied: "Atlassian refused the request.",
  invalid_state: "The connection request expired. Try again.",
  no_site: "Tride may not read any Jira site with this account. Choose a site and allow all permissions.",
  not_configured: "Jira is turned off. An administrator can turn it on.",
};

export function jiraConsentError(reason: string | null): string {
  return (reason && CONSENT_ERRORS[reason]) || "Jira could not be connected. Try again.";
}
