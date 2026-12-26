import type { Attachment, ProjectFile } from "@/lib/api";

const METADATA_REFRESH_WINDOW_MS = 120_000;

/** Summaries and tags arrive after indexing. Keep a bounded refresh window. */
export function fileRefreshInterval(files: ProjectFile[], now = Date.now()): number | false {
  const attachments = files.flatMap((file) => file.attachments);
  if (attachments.some((item) => item.status === "in_progress")) return 2000;
  const awaitingMetadata = attachments.some((item) => {
    if (item.status !== "completed" || item.summary || item.summary_error || !item.completed_at) return false;
    const age = now - Date.parse(item.completed_at);
    return age >= 0 && age < METADATA_REFRESH_WINDOW_MS;
  });
  if (awaitingMetadata) return 2000;
  return attachments.some((item) => item.status === "failed") ? 10000 : false;
}

export function processingAttachment(attachments: Attachment[]): Attachment | undefined {
  return attachments.find((item) => item.status === "failed")
    ?? attachments.find((item) => item.status === "in_progress")
    ?? attachments[0];
}

export function processingFailureMessage(error: string | null): string {
  const detail = (error ?? "").toLowerCase();
  if (detail.includes("parse_service_url")) {
    return "The parsing service is not configured. Contact a project owner.";
  }
  if (/connection refused|connecterror|all connection attempts failed/.test(detail)) {
    return "The processing service is unavailable. Try again when it is running.";
  }
  if (detail.includes("no readable text")) {
    return "No readable text was found in this file, so it will not appear in search.";
  }
  if (/exceeds limit|document too large/.test(detail)) {
    return "This file is too large to process. Upload a smaller file.";
  }
  if (/source file not found|storage fetch failed/.test(detail)) {
    return "The source file could not be read. Upload it again or reconnect its source.";
  }
  if (/timeout|timed out/.test(detail)) {
    return "Processing took too long. Try again.";
  }
  if (detail.startsWith("embed failed:")) {
    return "Indexing could not finish. Try again.";
  }
  if (detail.startsWith("queue failed:")) {
    return "Processing could not be scheduled. Try again.";
  }
  return "This file could not be processed. Try again.";
}
