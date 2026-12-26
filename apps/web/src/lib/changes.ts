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

/** Why the file changed: the person's own reason, else the one given with the
 *  suggestion they applied. A suggestion's reason never explains its dismissal. */
export function changeReason(change: ProjectChange): string | null {
  if (change.action !== "suggestion_applied") return decisionReason(change);
  return change.reason ?? change.proposal_rationale ?? change.proposal_title;
}

const DECISIONS: Record<string, string> = {
  suggestion_applied: "Applied",
  suggestion_noted: "Added as note",
  suggestion_dismissed: "Dismissed",
  suggestion_resolved: "Done",
  suggestion_reopened: "Reopened",
};

export function decision(change: Pick<ProjectChange, "action">): string {
  return DECISIONS[change.action] ?? "Changed";
}

/** The suggested text is in use now, in the file or as a note on it. */
export function isAccepted(change: Pick<ProjectChange, "action">): boolean {
  return change.action === "suggestion_applied" || change.action === "suggestion_noted";
}

/** Like `changeReason`, for lists that already show the title. */
export function decisionReason(
  change: Pick<ProjectChange, "action" | "reason" | "proposal_rationale">,
): string | null {
  if (!isAccepted(change)) return change.reason;
  return change.reason ?? change.proposal_rationale;
}

/** Title of a suggestion that was decided without changing the file. Nothing
 *  else says what it was about. */
export function unappliedSuggestion(change: ProjectChange): string | null {
  return change.action === "suggestion_applied" ? null : change.proposal_title;
}

/** What happened, worded to follow the actor: "Alex" + "edited notes.md". */
export function changeAction(change: ProjectChange, target = change.filename): string {
  const { from, to } = change.details;
  switch (change.action) {
    case "uploaded":
      return `uploaded ${target}`;
    case "created":
      return `created ${target}`;
    case "edited":
      return `edited ${target}`;
    case "replaced":
      return `replaced ${target} with a new version`;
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
    case "suggestion_noted":
      return `added a note to ${target}`;
    case "note_removed":
      return change.details.file_changed
        ? `removed a note from ${target} because the file changed`
        : `removed a note from ${target}`;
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

const SHORT_ACTIONS: Record<string, string> = {
  uploaded: "uploaded",
  created: "created",
  edited: "edited",
  replaced: "replaced",
  version_restored: "restored to an earlier version",
  renamed: "renamed",
  moved: "moved",
  archived: "archived",
  unarchived: "restored from the archive",
  deleted: "deleted",
  synced: "synced",
  suggestion_applied: "suggestion applied",
  suggestion_noted: "note added",
  note_removed: "note removed",
  suggestion_dismissed: "suggestion dismissed",
  suggestion_resolved: "suggestion closed",
  suggestion_reopened: "suggestion reopened",
};

/** What happened without saying who, worded to follow a file name. */
export function shortAction(change: ProjectChange): string {
  return SHORT_ACTIONS[change.action] ?? "changed";
}

/** `filenames` has one entry per changed file, newest first. */
export type ChangeGroup = { change: ProjectChange; filenames: string[] };

const BULK_ACTIONS = new Set([
  "uploaded",
  "created",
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
  const groups: { change: ProjectChange; oldest: ProjectChange; files: Map<string, string> }[] =
    [];
  for (const change of changes) {
    // Nobody did this. It belongs in the file's own history only.
    if (change.action === "baseline") continue;
    const last = groups.at(-1);
    if (last && isSameBulkAction(last.oldest, change)) {
      last.oldest = change;
      if (!last.files.has(change.file_id)) last.files.set(change.file_id, change.filename);
    } else {
      groups.push({ change, oldest: change, files: new Map([[change.file_id, change.filename]]) });
    }
  }
  return groups.map(({ change, files }) => ({ change, filenames: [...files.values()] }));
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

export function groupTarget({ change, filenames }: ChangeGroup): string {
  return filenames.length === 1 ? change.filename : `${filenames.length} files`;
}

export function groupAction(group: ChangeGroup): string {
  const { change, filenames } = group;
  if (filenames.length === 1) return changeAction(change);
  return changeAction({ ...change, details: {} }, groupTarget(group));
}
