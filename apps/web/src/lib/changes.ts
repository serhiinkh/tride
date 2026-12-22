import type { ProjectChange } from "./api";

/** The person behind a change. Most changes come through that person's agent, so
 *  the app names only the person. The agent is recorded but not shown. */
export function changeActor(
  change: Pick<ProjectChange, "via" | "actor_name" | "client_name">,
): string {
  if (change.via === "sync") return `${change.client_name ?? "Connected source"} sync`;
  if (change.via === "unknown") return "Unknown";
  return change.actor_name ?? "Unnamed member";
}

/** What happened, worded to follow the actor: "Alex" + "edited notes.md". */
export function changeAction(change: ProjectChange, target = change.filename): string {
  const { from, to } = change.details;
  switch (change.action) {
    case "uploaded":
      return `uploaded ${target}`;
    case "edited":
      return `edited ${target}`;
    case "version_restored":
      return `restored an earlier version of ${target}`;
    case "renamed":
      return from && to ? `renamed ${from} to ${to}` : `renamed ${target}`;
    case "moved":
      return to ? `moved ${target} to ${folderName(to)}` : `moved ${target}`;
    case "archived":
      return `archived ${target}`;
    case "unarchived":
      return `restored ${target} from the archive`;
    case "deleted":
      return `deleted ${target}`;
    case "synced":
      return `updated ${target}`;
    case "baseline":
      return `saved ${target} as it was before history began`;
    case "suggestion_applied":
      return `applied a suggestion to ${target}`;
    case "suggestion_dismissed":
      return `dismissed a suggestion for ${target}`;
    case "suggestion_resolved":
      return `closed a suggestion for ${target}`;
    case "suggestion_reopened":
      return `reopened a suggestion for ${target}`;
    default:
      return `changed ${target}`;
  }
}

function folderName(path: string): string {
  return path.replace(/^\/|\/$/g, "") || "the top level";
}

export type ChangeGroup = { change: ProjectChange; count: number };

const BULK_ACTIONS = new Set([
  "uploaded",
  "moved",
  "archived",
  "unarchived",
  "deleted",
  "synced",
]);
const BULK_GAP_MS = 60_000;

/** One sync, folder deletion or bulk upload changes many files in a row, so
 *  they read as one entry. Edits and decisions always stay separate. */
export function groupChanges(changes: ProjectChange[]): ChangeGroup[] {
  const groups: { change: ProjectChange; oldest: ProjectChange; files: Set<string> }[] = [];
  for (const change of changes) {
    // Nobody did this. It belongs in the file's own history only.
    if (change.action === "baseline") continue;
    const last = groups.at(-1);
    if (last && isSameBulkAction(last.oldest, change)) {
      last.oldest = change;
      last.files.add(change.file_id);
    } else {
      groups.push({ change, oldest: change, files: new Set([change.file_id]) });
    }
  }
  return groups.map(({ change, files }) => ({ change, count: files.size }));
}

function isSameBulkAction(newer: ProjectChange, older: ProjectChange): boolean {
  return (
    BULK_ACTIONS.has(older.action) &&
    newer.action === older.action &&
    newer.via === older.via &&
    newer.actor_user_id === older.actor_user_id &&
    newer.client_name === older.client_name &&
    Date.parse(newer.created_at) - Date.parse(older.created_at) <= BULK_GAP_MS
  );
}

export function groupAction({ change, count }: ChangeGroup): string {
  if (count === 1) return changeAction(change);
  return changeAction({ ...change, details: {} }, `${count} files`);
}
