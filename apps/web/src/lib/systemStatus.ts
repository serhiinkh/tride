import type { FailedJob, SystemStatus } from "./api";

const TASKS: Record<string, string> = {
  ingest_job: "Read a file",
  retry_ingest_job: "Read a file",
  embed_batch_job: "Make a file searchable",
  index_file_notes_job: "Make notes searchable",
  summarize_job: "Write a summary",
  delete_project_files_job: "Delete the files of a removed project",
  delete_source_files_job: "Delete the files of a disconnected folder",
  connect_document_job: "Prepare the connections of a file",
  compare_sections_job: "Find connections of a file",
  connected_source_sync_job: "Sync a Google Drive folder",
  connected_source_access_job: "Check who can open Google Drive files",
  connected_source_changes_job: "Look for changes in Google Drive",
  jira_source_sync_job: "Read tickets from Jira",
  ticket_text_job: "Prepare tickets for search",
  prepare_embeddings_job: "Prepare documents for another search model",
  delete_embeddings_job: "Delete old vectors",
  google_groups_job: "Read Google Groups",
  connected_sources_due_job: "Look for Google Drive folders to sync",
};

const REASONS: Record<FailedJob["reason"], string> = {
  worker_stopped: "The worker stopped during the job.",
  no_answer: "A service did not answer.",
  other: "The job ended with an error.",
};

export const taskLabel = (task: string) => TASKS[task] ?? task;
export const reasonLabel = (reason: FailedJob["reason"]) => REASONS[reason];

function duration(seconds: number): string {
  if (seconds < 60) return "less than a minute";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return minutes === 1 ? "1 minute" : `${minutes} minutes`;
  const hours = Math.floor(minutes / 60);
  return hours === 1 ? "1 hour" : `${hours} hours`;
}

const number = new Intl.NumberFormat("en-US");

export function queueSummary({ waiting, running, longest_wait_seconds: wait }: SystemStatus): string {
  if (!waiting && !running) return "No jobs are waiting";
  const counts = `${number.format(waiting)} waiting, ${number.format(running)} running`;
  return waiting && wait >= 60 ? `${counts}. The oldest has waited ${duration(wait)}` : counts;
}
