import type { Attachment } from "@/lib/api";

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
