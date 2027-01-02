/**
 * Typed API client for the Tride backend.
 *
 * Auth is cookie-based — `credentials: "include"` sends the HttpOnly session
 * cookie set by /v1/auth/login. The Vite dev server proxies /v1 and /healthz
 * to the API on :18000 so the browser sees both as same-origin
 * (no CORS config required for dev).
 *
 * Namespaces land alongside the UI increments that consume them:
 * UI-1 added `auth`. UI-2 adds `projects`. File / search namespaces follow.
 */

/** The code of an API answer while Tride has no database. */
const CODE = "tride_unavailable";

function isUnavailable(status: number, body: unknown): boolean {
  return (
    status === 503 && !!body && typeof body === "object" && "code" in body && body.code === CODE
  );
}

let unavailable = false;
const listeners = new Set<() => void>();

/** If Tride has a database, as far as the last answers say. */
export const availability = {
  get: () => unavailable,
  set(value: boolean) {
    if (unavailable === value) return;
    unavailable = value;
    for (const listener of listeners) listener();
  },
  subscribe(listener: () => void) {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  },
};

export class ApiError extends Error {
  /** Tride has no database right now. */
  public readonly unavailable: boolean;

  constructor(
    public readonly status: number,
    public readonly body: unknown,
    message?: string,
  ) {
    const unavailable = isUnavailable(status, body);
    super(message ?? (unavailable ? "Tride is temporarily unavailable." : `HTTP ${status}`));
    this.name = "ApiError";
    this.unavailable = unavailable;
    // Every request ends here when it fails, so one of them is enough to show the page.
    if (unavailable) availability.set(true);
  }

  /** Best-effort human-readable detail extracted from FastAPI's error body. */
  detail(): string {
    if (this.body && typeof this.body === "object" && "detail" in this.body) {
      const d = (this.body as { detail: unknown }).detail;
      if (typeof d === "string") return d;
      try {
        return JSON.stringify(d);
      } catch {
        /* fall through */
      }
    }
    return this.message;
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(path, {
    credentials: "include",
    ...init,
    headers,
  });

  if (!res.ok) {
    const body = await res.json().catch(() => null);
    // The cloud load balancer limits sign-in attempts and answers without JSON.
    throw new ApiError(
      res.status,
      body,
      res.status === 429 ? "Too many attempts. Wait a minute and try again." : undefined,
    );
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

// --- Types ---

export type User = {
  avatar_url?: string | null;
  id: string;
  email: string;
  name: string | null;
  is_admin: boolean;
  created_at: string;
};

export type LoginInput = { email: string; password: string };
export type RegisterInput = { email: string; password: string; name?: string };
export type ActivateInput = { token: string; password: string; name?: string };

export type RegistrationStatus = { bootstrap: boolean };
export type SignInProvider = { id: string; label: string; start_url: string };
export type Invitation = { email: string };

export type ProjectRole = "owner" | "member";

export type Project = {
  avatar_url?: string | null;
  id: string;
  name: string;
  slug: string;
  description: string | null;
  created_by_user_id: string;
  knowledge_review_interval_days: number;
  knowledge_review_last_run_at: string | null;
  created_at: string;
  /** The current user's role in this project (set by the API for the requester). */
  your_role: ProjectRole | null;
};

export type ProjectCreateInput = { name: string; slug?: string; description?: string };
export type ProjectUpdateInput = {
  name?: string;
  description?: string;
  knowledge_review_interval_days?: number;
};

export type AttachmentStatus = "in_progress" | "completed" | "failed";

export type Attachment = {
  id: string;
  store_id: string;
  status: AttachmentStatus;
  attributes: Record<string, unknown>;
  chunking_strategy: Record<string, unknown>;
  pending_chunk_count: number | null;
  error: string | null;
  /** Auto-generated 2-3 sentence summary; null until summarization runs
   *  (or if it failed — see `summary_error`). */
  summary: string | null;
  /** Short categorical label (e.g. "System Architecture"); null until
   *  summarization runs. UI groups by exact match. */
  label: string | null;
  /** Set when a summarization attempt failed (typically the model
   *  returned non-JSON). Distinguishes "tried + failed" from "never
   *  attempted" — both leave `summary` null. Re-run the backfill CLI
   *  with --retry-failed to attempt again. */
  summary_error: string | null;
  created_at: string;
  completed_at: string | null;
};

export type ProjectFile = {
  /** Automatic topics. Optional for older API versions. */
  tags?: string[];
  /** Such as "meeting_notes". Null or "unknown" when Tride could not tell. */
  document_kind?: string | null;
  /** Optional for older API versions. */
  note_count?: number;
  /** Anyone with the link can open it in Google Drive. */
  is_public?: boolean;
  id: string;
  project_id: string;
  folder_id: string | null;
  folder_path: string;
  folder_display_path: string;
  filename: string;
  mime_type: string;
  byte_size: number;
  sha256: string;
  source_type: "direct_upload" | "connector" | string;
  source_provider: string | null;
  external_id: string | null;
  created_at: string;
  archived_at: string | null;
  attachments: Attachment[];
};

export type ExtractedText = {
  content: string;
  next_offset: number | null;
};

export type EditableText = {
  content: string;
  sha256: string;
};

export type EditableTextUpdate = {
  content: string;
  expected_sha256: string;
  reason?: string;
};

export type GoogleDriveApp = {
  status: "not_set_up" | "on" | "off";
  managed_by_server: boolean;
  client_id: string;
  redirect_uri: string;
  connected_folders: number;
};

/** Reads who is in the groups that connected files are shared with. */
export type FailedJob = {
  id: string;
  task: string;
  project_name: string | null;
  tries: number;
  failed_at: string;
  reason: "worker_stopped" | "no_answer" | "other";
};

export type ModelState = {
  kind: "generation" | "embedding" | "decision";
  model: string;
  last_request_at: string;
  failing: boolean;
  /** Failed requests since the last one that worked. */
  failures: number;
  failing_since: string | null;
  reason: "access" | "limit" | "not_found" | "other" | null;
  /** Google does not promise yet where it processes requests to this model. */
  no_residency: boolean;
};

export type ModelOption = { value: string; model: string; provider: string | null };

export type RoleChoice = {
  role: "base" | "decision";
  /** null when the server setting counts. */
  chosen: string | null;
  problem: "unknown" | "no_key" | null;
  server_setting: ModelOption;
  options: ModelOption[];
};

export type EmbeddingStatus = {
  /** "waiting": another model is in the settings. "stopped": the work failed several times. */
  state: "current" | "waiting" | "preparing" | "stopped";
  /** The one that search uses. */
  model: string;
  next_model: string | null;
  texts: number;
  /** Prepared by the next model. */
  ready: number;
  estimated_tokens: number | null;
  estimated_cost_usd: string | null;
  seconds_left: number | null;
  /** Vectors that search does not use. */
  old: { id: number; model: string; texts: number; deleting: boolean }[];
};

export type SystemStatus = {
  /** The commit that the running code comes from. */
  commit: string | null;
  local_changes: boolean;
  waiting: number;
  running: number;
  longest_wait_seconds: number;
  worker_missing: boolean;
  failed_count: number;
  failed: FailedJob[];
};

export type GoogleGroups = {
  status: "not_connected" | "connected" | "error";
  account_email: string | null;
  last_error: string | null;
  checked_at: string | null;
  groups: number;
  unreadable_groups: number;
};

export type GoogleDriveAppInput = {
  enabled: boolean;
  client_id: string;
  /** null keeps the saved one. */
  client_secret: string | null;
};

export type JiraApp = {
  status: "not_set_up" | "on" | "off";
  client_id: string;
  redirect_uri: string;
  connected_accounts: number;
};

export type JiraAppInput = {
  enabled: boolean;
  client_id: string;
  /** null keeps the saved one. */
  client_secret: string | null;
};

export type JiraAccount = {
  is_on: boolean;
  status: "not_connected" | "connected" | "error";
  name: string | null;
  sites: string[];
  last_error: string | null;
};

/** A Jira project that the Tride project reads. */
export type JiraSource = {
  id: string;
  key: string;
  name: string;
  site_name: string;
  url: string;
  status: "syncing" | "active" | "error";
  last_error: string | null;
  last_sync_at: string | null;
  /** Only those that the signed-in person can see. */
  ticket_count: number;
  can_remove: boolean;
};

export type JiraSources = {
  is_on: boolean;
  /** The project uses Jira, but this person has to connect an account to see it. */
  needs_account: boolean;
  sources: JiraSource[];
};

export type JiraProject = {
  site_id: string;
  site_name: string;
  id: string;
  key: string;
  name: string;
  is_added: boolean;
};

export const JIRA_TICKETS_PER_PAGE = 100;

export type JiraTicket = {
  id: string;
  title: string;
  summary: string;
  status: string | null;
  url: string | null;
  updated_at: string | null;
};

export type JiraConnection = {
  kind: string;
  /** This ticket says it about the other one. */
  outgoing: boolean;
  title: string;
  ticket_id: string | null;
  file_id: string | null;
};

export type JiraTicketDetails = {
  ticket: JiraTicket;
  source_id: string;
  source_name: string;
  labels: string[];
  /** Markdown, as of the last sync. */
  description: string;
  /** Null for a ticket with only a title. */
  summary: string | null;
  summary_is_coming: boolean;
  connections: JiraConnection[];
};

/** As Jira has it now, in Markdown. */
export type JiraTicketText = {
  ticket: JiraTicket;
  labels: string[];
  /** The saved summary is older than this text, and a new one is being written. */
  summary_is_coming: boolean;
  description: string;
  comments: { author: string; text: string; created_at: string | null }[];
  has_more_comments: boolean;
};

export type ConnectedSource = {
  id: string;
  project_id: string;
  provider: string;
  display_name: string;
  status: string;
  root_external_id: string | null;
  root_name: string | null;
  scopes: string[];
  last_sync_at: string | null;
  next_sync_at: string | null;
  last_error: string | null;
  /** False when the caller can open none of its files. */
  in_files?: boolean;
  can_disconnect: boolean;
  /** It stopped syncing, and the caller may continue it with new Google access. */
  can_reconnect: boolean;
  created_at: string;
  updated_at: string;
};

export type ConnectedSourceItem = {
  id: string;
  connected_source_id: string;
  project_id: string;
  file_id: string | null;
  item_type: "folder" | "file" | string;
  external_id: string;
  parent_external_id: string | null;
  name: string;
  display_path: string;
  provider_mime_type: string | null;
  content_mime_type: string | null;
  sync_status: string;
  last_error: string | null;
  trashed: boolean;
  ignored_at: string | null;
  ignored_by_user_id: string | null;
  provider_metadata: Record<string, unknown>;
  last_seen_at: string | null;
  last_synced_at: string | null;
  created_at: string;
  updated_at: string;
};

export type ConnectedSourceFileEntry = {
  item: ConnectedSourceItem;
  file: ProjectFile;
};

export type ConnectedSourceBrowser = {
  source: ConnectedSource;
  current_folder: ConnectedSourceItem | null;
  breadcrumbs: ConnectedSourceItem[];
  folders: ConnectedSourceItem[];
  file_entries: ConnectedSourceFileEntry[];
  files: ProjectFile[];
};

export type GoogleDriveLocation = "my_drive" | "shared_with_me" | "shared_drives";

export type GoogleDriveFolder = {
  id: string;
  name: string;
  /** False for files, shown for context and never selectable. */
  is_folder: boolean;
  shared_drive: boolean;
};

export type GoogleDriveFolderPage = {
  folders: GoogleDriveFolder[];
  next_page_token: string | null;
};

export type GoogleDriveFolderQuery = {
  location: GoogleDriveLocation;
  parentId?: string | null;
  q?: string | null;
  pageToken?: string | null;
};

export type GoogleDriveFolderSelection = {
  id: string;
  name?: string | null;
};

export type GoogleDriveCreateSourcesInput = {
  folders: GoogleDriveFolderSelection[];
};

export type ProjectBriefStatus = "empty" | "pending" | "ready" | "unavailable";

export type UsageMetrics = {
  request_count: number;
  successful_count: number;
  failed_count: number;
  cancelled_count: number;
  usage_available_count: number;
  cost_available_count: number;
  cost_missing_usage_count: number;
  cost_missing_pricing_count: number;
  cost_failed_request_count: number;
  total_tokens: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  estimated_cost_usd: string | null;
  avg_latency_ms: number | null;
};

export type UsageReport = {
  period_start: string;
  period_end: string;
  totals: UsageMetrics;
  activities: Array<UsageMetrics & { activity: "answer_generation" | "answer_planning" | "citation_checks" | "search_embeddings" | "search_rewrite" | "document_embeddings" | "document_connections" | "document_summaries" | "project_introductions" | "other" }>;
  models: Array<UsageMetrics & {
    provider: string;
    model: string;
    route: string;
    kind: string;
  }>;
};

export type ProjectBrief = {
  status: ProjectBriefStatus;
  file_count: number;
  ready_file_count: number;
  labels: { label: string; count: number }[];
  /** What the files are about, in a few words. Null means show the project name. */
  title: string | null;
  overview: string | null;
  questions: string[];
  generated_at: string | null;
  stale: boolean;
};

export type SuggestedUpdateStatus = "open" | "resolved" | "dismissed";

export type SuggestedUpdate = {
  id: string;
  project_id: string;
  target_file_id: string;
  target_file_sha256: string;
  status: SuggestedUpdateStatus;
  title: string;
  patch: string | null;
  reason: string | null;
  citations: Array<Record<string, unknown>>;
  source_client_id: string | null;
  source_user_id: string | null;
  created_at: string;
  updated_at: string;
  status_changed_at: string | null;
};

/** What applying would do to the file as it is now. `conflict` means the same lines changed. */
/** A correction to a file that Tride cannot edit. */
export type FileNote = {
  id: string;
  title: string;
  old_text: string;
  new_text: string;
  reason: string | null;
  created_by_name: string | null;
  created_at: string;
  /** The file may already say what the note says. */
  file_changed_since: boolean;
};

export type SuggestedUpdatePreview = {
  state: "ready" | "conflict" | "invalid" | "read_only";
  before: string | null;
  /** In a conflict, the file with the suggested version of the lines in question. */
  after: string | null;
  sha256: string | null;
};

export type SuggestedUpdateStatusUpdate = {
  status: SuggestedUpdateStatus;
  reason?: string;
};

export type ProjectChange = {
  /** Per-project sequence. Higher is newer. */
  number: number;
  file_id: string;
  filename: string;
  action: string;
  via: "web" | "agent" | "sync" | "unknown";
  actor_user_id: string | null;
  actor_name: string | null;
  client_name: string | null;
  reason: string | null;
  suggested_update_id: string | null;
  proposal_title: string | null;
  proposal_rationale: string | null;
  proposed_by_name: string | null;
  after_sha256: string | null;
  /** True when the text of this version is saved and can be compared. */
  has_content: boolean;
  details: {
    from?: string;
    to?: string;
    from_number?: number;
    title?: string;
    file_changed?: boolean;
  };
  created_at: string;
};

export type ProjectChanges = {
  changes: ProjectChange[];
  next_before_number: number | null;
};

export type ProjectChangeContent = {
  before: string | null;
  after: string;
  before_missing: boolean;
};

export type FileMetadataUpdate = {
  filename?: string;
  folder_id?: string | null;
};

export type Folder = {
  id: string;
  project_id: string;
  parent_folder_id: string | null;
  name: string;
  path: string;
  display_path: string;
  created_at: string;
  updated_at: string;
  archived_at: string | null;
};

export type CreateFolderInput = { name: string; parent_folder_id?: string | null };
export type RenameFolderInput = { name: string };

export type Chunk = {
  id: string;
  store_file_id: string;
  store_id: string;
  file_id: string;
  ordinal: number;
  page_no: number | null;
  content: string;
};

export type FileUploadInput = {
  file: File;
  /** Optional override; defaults to {} server-side. */
  chunkingStrategy?: Record<string, unknown>;
  /** Optional StoreFile-level attributes for filter-time scoping. */
  attributes?: Record<string, unknown>;
  /** When set, the file lands inside this folder. NULL/undefined = project root. */
  folderId?: string;
};

export type Member = {
  avatar_url?: string | null;
  project_id: string;
  user_id: string;
  email: string;
  name: string | null;
  role: ProjectRole;
  added_at: string;
  /** True when the user has been invited but hasn't activated their account. */
  is_pending: boolean;
  /** Set only on the response of POST /members for a freshly-created pending
   *  user; gives the admin a link to share while we don't have email yet. */
  activation_url: string | null;
};

export type AddMemberInput = { email: string };

export type OAuthConsentRequest = {
  id: string;
  client: {
    client_id: string;
    client_name: string;
  };
  scopes: string[];
  projects: Array<{
    id: string;
    slug: string;
    name: string;
    role: ProjectRole;
  }>;
  expires_at: string;
};

export type OAuthRedirect = { redirect_url: string };

export type OAuthConnectedApp = {
  /** One approval. An agent can have several, for example on two computers. */
  id: string;
  client_id: string;
  client_name: string;
  project_id: string;
  project_slug: string;
  project_name: string;
  scopes: string[];
  granted_at: string;
  expires_at: string;
  last_used_at: string | null;
};

// --- Chat ---

export type Chat = {
  id: string;
  project_id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

export type ChatMessageRole = "user" | "assistant";

/** Result of the automatic check of one claim. `marker` counts the answer's groups of
 *  `[N]` from 0. `quote` is the supporting sentence, copied from the passage. */
export type CitationCheck = { marker: number; supported: boolean; quote: string | null };

export type Citation = {
  chunk_id: string;
  /** Null for a part of a Jira ticket, which has a `ticket_id`. */
  file_id: string | null;
  store_file_id: string | null;
  ticket_id?: string | null;
  /** Of a ticket, its key and title. */
  filename: string;
  folder_path: string;
  page_no: number | null;
  /** Such as "dated 2026-12, valid from 2027-02-01". Missing on older answers. */
  dates?: string | null;
  content: string;
  score: number;
  /** Missing until the answer was checked. */
  checks?: CitationCheck[] | null;
};

/** Replay record of one tool the chat agent invoked while answering.
 *  Persisted on the assistant message so a page reload still shows the
 *  "Searching … / Found N results" strip. */
export type ToolResultItem = {
  kind: "passage" | "file" | "folder";
  title: string;
  excerpt: string;
  path: string | null;
  source: Citation | null;
  source_truncated: boolean;
};
/** A suggested update shown in an answer. Its state is on the suggested update. */
export type SuggestedUpdateRef = {
  suggested_update_id: string;
  file_id: string;
  filename: string;
  title: string;
  lines_added: number;
  lines_removed: number;
};
/** A new file prepared in an answer. It exists only there until the person creates it. */
export type FileDraft = {
  filename: string;
  folder_id: string | null;
  folder_path: string;
  content: string;
  created_file_id: string | null;
};
export type ToolResult = {
  items: ToolResultItem[];
  total: number;
  /** Prepared in this answer. */
  proposal?: (SuggestedUpdateRef & { patch: string }) | null;
  draft?: FileDraft | null;
  /** Open ones that already existed when the answer looked them up. */
  suggestions?: SuggestedUpdateRef[];
};

export type ToolEvent = {
  /** Provider-assigned id (Gemini) or one synthesized by the agent. */
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  /** One-line UI summary like "8 results for 'fieldsense architecture'". */
  summary: string;
  result?: ToolResult | null;
};

export type ChatMessage = {
  status?: "completed" | "stopped";
  id: string;
  chat_id: string;
  role: ChatMessageRole;
  content: string;
  citations: Citation[] | null;
  /** Set on assistant messages produced by the agent. Null on user
   *  messages and on legacy assistant messages predating the agent. */
  tool_events: ToolEvent[] | null;
  created_at: string;
};

export type ChatWithMessages = { chat: Chat; messages: ChatMessage[] };

export type CreateChatInput = { title?: string };
export type RenameChatInput = { title: string };
/** Per-message agent mode. "standard" runs normally; "thinking" enables
 *  Gemini's extended-reasoning mode (visible thoughts, slightly higher
 *  latency, better answers on hard synthesis questions). */
export type ChatMode = "standard" | "thinking";
export type SendMessageInput = {
  content: string;
  mode?: ChatMode;
  /** Edit-and-resend: when set, the chat is truncated from this user
   *  message id (inclusive) before `content` runs as a fresh user
   *  turn. The original message + its assistant reply are deleted. */
  replace_from_message_id?: string;
  request_id?: string;
};
export type MessagePair = { user: ChatMessage; assistant: ChatMessage };

export type StreamEvent =
  | { event: "user"; data: ChatMessage }
  | { event: "token"; data: { text: string } }
  | {
      event: "tool_call";
      data: { id: string; name: string; arguments: Record<string, unknown> };
    }
  | {
      event: "tool_result";
      data: { id: string; name: string; summary: string; result?: ToolResult | null };
    }
  /** Cumulative citation snapshot fired after each `search` tool call.
   *  Lets the streaming UI promote inline `[N]` markers to clickable
   *  badges live, before the terminal `assistant` event arrives. Each
   *  event REPLACES the prior list (it's not a delta). */
  | { event: "citations"; data: { citations: Citation[] } }
  /** A streamed chunk of the model's reasoning, only fired when
   *  thinking mode is on. Client groups chunks by `id` (one thought per
   *  planning round) and renders as a brain pill in the tool strip. */
  | { event: "thought"; data: { id: string; text: string } }
  /** Reset the in-flight streaming text. Sent when the agent coaches
   *  a no-search round — the streamed text from that round was invalid
   *  and the corrected answer is about to start. Rare. */
  | { event: "text_clear"; data: Record<string, never> }
  | { event: "assistant"; data: ChatMessage }
  | { event: "error"; data: { message: string } };

// --- Namespaced surface ---

export const api = {
  auth: {
    me: (): Promise<User> => apiFetch("/v1/auth/me"),
    updateProfile: (input: {name: string}): Promise<User> => apiFetch("/v1/auth/me", {method:"PATCH", body:JSON.stringify(input)}),
    login: (input: LoginInput): Promise<User> =>
      apiFetch("/v1/auth/login", { method: "POST", body: JSON.stringify(input) }),
    register: (input: RegisterInput): Promise<User> =>
      apiFetch("/v1/auth/register", { method: "POST", body: JSON.stringify(input) }),
    logout: (): Promise<void> => apiFetch("/v1/auth/logout", { method: "POST" }),
    registrationStatus: (): Promise<RegistrationStatus> =>
      apiFetch("/v1/auth/registration-status"),
    providers: (): Promise<SignInProvider[]> => apiFetch("/v1/auth/providers"),
    invitation: (token: string): Promise<Invitation> =>
      apiFetch(`/v1/auth/invitation/${encodeURIComponent(token)}`),
    activate: (input: ActivateInput): Promise<User> =>
      apiFetch("/v1/auth/activate", { method: "POST", body: JSON.stringify(input) }),
  },
  projects: {
    list: (): Promise<Project[]> => apiFetch("/v1/projects"),
    get: (id: string): Promise<Project> => apiFetch(`/v1/projects/${id}`),
    create: (input: ProjectCreateInput): Promise<Project> =>
      apiFetch("/v1/projects", { method: "POST", body: JSON.stringify(input) }),
    update: (id: string, input: ProjectUpdateInput): Promise<Project> =>
      apiFetch(`/v1/projects/${id}`, { method: "PATCH", body: JSON.stringify(input) }),
    delete: (id: string): Promise<void> =>
      apiFetch(`/v1/projects/${id}`, { method: "DELETE" }),
  },
  files: {
    retry: (projectId: string, fileId: string): Promise<ProjectFile> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/retry`, { method: "POST" }),
    list: (
      projectId: string,
      opts: { folderId?: string; rootOnly?: boolean } = {},
    ): Promise<ProjectFile[]> => {
      const qs = new URLSearchParams();
      if (opts.folderId) qs.set("folder_id", opts.folderId);
      if (opts.rootOnly) qs.set("root_only", "true");
      const qstr = qs.toString();
      return apiFetch(
        `/v1/projects/${projectId}/files${qstr ? `?${qstr}` : ""}`,
      );
    },
    get: (projectId: string, fileId: string): Promise<ProjectFile> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}`),
    content: async (projectId: string, fileId: string): Promise<Blob> => {
      const path = `/v1/projects/${projectId}/files/${fileId}/download`;
      const res = await fetch(path, { credentials: "include" });
      if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => null));
      return res.blob();
    },
    extractedText: (projectId: string, fileId: string, offset: number): Promise<ExtractedText> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/extracted-text?offset=${offset}`),
    text: (projectId: string, fileId: string): Promise<EditableText> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/text`),
    updateText: (
      projectId: string,
      fileId: string,
      input: EditableTextUpdate,
    ): Promise<ProjectFile> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/text`, {
        method: "PUT",
        body: JSON.stringify(input),
      }),
    replace: (
      projectId: string,
      fileId: string,
      input: { file: File; reason?: string },
    ): Promise<ProjectFile> => {
      const fd = new FormData();
      fd.append("file", input.file);
      if (input.reason) fd.append("reason", input.reason);
      return apiFetch(`/v1/projects/${projectId}/files/${fileId}/content`, {
        method: "PUT",
        body: fd,
      });
    },
    updateMetadata: (
      projectId: string,
      fileId: string,
      input: FileMetadataUpdate,
    ): Promise<ProjectFile> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/metadata`, {
        method: "PATCH",
        body: JSON.stringify(input),
      }),
    upload: (projectId: string, input: FileUploadInput): Promise<ProjectFile> => {
      const fd = new FormData();
      fd.append("file", input.file);
      if (input.chunkingStrategy) {
        fd.append("chunking_strategy", JSON.stringify(input.chunkingStrategy));
      }
      if (input.attributes) {
        fd.append("attributes", JSON.stringify(input.attributes));
      }
      if (input.folderId) {
        fd.append("folder_id", input.folderId);
      }
      return apiFetch(`/v1/projects/${projectId}/files`, { method: "POST", body: fd });
    },
    delete: (projectId: string, fileId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}`, { method: "DELETE" }),
    archive: (projectId: string, fileId: string): Promise<ProjectFile> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/archive`, {
        method: "POST",
      }),
    restore: (projectId: string, fileId: string): Promise<ProjectFile> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/restore`, {
        method: "POST",
      }),
    chunks: (
      projectId: string,
      fileId: string,
      opts: {
        aroundChunkId?: string;
        window?: number;
        limit?: number;
        offset?: number;
      } = {},
    ): Promise<Chunk[]> => {
      const qs = new URLSearchParams();
      if (opts.aroundChunkId) qs.set("around_chunk_id", opts.aroundChunkId);
      if (opts.window != null) qs.set("window", String(opts.window));
      if (opts.limit != null) qs.set("limit", String(opts.limit));
      if (opts.offset != null) qs.set("offset", String(opts.offset));
      const qstr = qs.toString();
      return apiFetch(
        `/v1/projects/${projectId}/files/${fileId}/chunks${qstr ? `?${qstr}` : ""}`,
      );
    },
  },
  brief: {
    get: (projectId: string): Promise<ProjectBrief> =>
      apiFetch(`/v1/projects/${projectId}/brief`),
  },
  admin: {
    usage: (days: number, project: string): Promise<UsageReport> => {
      const params = new URLSearchParams({ days: String(days) });
      if (project === "unattributed") params.set("unattributed", "true");
      else if (project !== "all") params.set("project_id", project);
      return apiFetch(`/v1/admin/usage?${params}`);
    },
    usageProjects: (): Promise<Array<{ id: string; name: string }>> =>
      apiFetch('/v1/admin/usage/projects'),
    models: (): Promise<ModelState[]> => apiFetch("/v1/admin/models"),
    modelChoices: (): Promise<RoleChoice[]> => apiFetch("/v1/admin/model-choices"),
    saveModelChoice: ({ role, model }: { role: RoleChoice["role"]; model: string | null }): Promise<RoleChoice[]> =>
      apiFetch(`/v1/admin/model-choices/${role}`, { method: "PUT", body: JSON.stringify({ model }) }),
    embeddings: (): Promise<EmbeddingStatus> => apiFetch("/v1/admin/embeddings"),
    prepareEmbeddings: (): Promise<EmbeddingStatus> =>
      apiFetch("/v1/admin/embeddings/prepare", { method: "POST" }),
    cancelEmbeddings: (): Promise<EmbeddingStatus> =>
      apiFetch("/v1/admin/embeddings/cancel", { method: "POST" }),
    deleteEmbeddings: (setId: number): Promise<void> =>
      apiFetch(`/v1/admin/embeddings/${setId}`, { method: "DELETE" }),
    system: (): Promise<SystemStatus> => apiFetch("/v1/admin/system"),
    googleDrive: (): Promise<GoogleDriveApp> => apiFetch("/v1/admin/apps/google-drive"),
    saveGoogleDrive: (input: GoogleDriveAppInput): Promise<GoogleDriveApp> =>
      apiFetch("/v1/admin/apps/google-drive", { method: "PUT", body: JSON.stringify(input) }),
    checkGoogleClient: (): Promise<{ problem: "refused" | "unreadable" | null }> =>
      apiFetch("/v1/admin/apps/google-drive/check"),
    googleGroups: (): Promise<GoogleGroups> => apiFetch("/v1/admin/apps/google-drive/groups"),
    /** Opened in a popup: starts Google consent. */
    googleGroupsConnectUrl: "/v1/admin/apps/google-drive/groups/connect",
    disconnectGoogleGroups: (): Promise<void> =>
      apiFetch("/v1/admin/apps/google-drive/groups", { method: "DELETE" }),
    jira: (): Promise<JiraApp> => apiFetch("/v1/admin/apps/jira"),
    saveJira: (input: JiraAppInput): Promise<JiraApp> =>
      apiFetch("/v1/admin/apps/jira", { method: "PUT", body: JSON.stringify(input) }),
  },
  jiraSources: {
    list: (projectId: string): Promise<JiraSources> => apiFetch(`/v1/projects/${projectId}/jira`),
    projects: (projectId: string): Promise<JiraProject[]> =>
      apiFetch(`/v1/projects/${projectId}/jira/projects`),
    add: (projectId: string, projects: Pick<JiraProject, "site_id" | "id">[]): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/jira/sources`, {
        method: "POST",
        body: JSON.stringify({ projects: projects.map(({ site_id, id }) => ({ site_id, id })) }),
      }),
    sync: (projectId: string, sourceId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/jira/sources/${sourceId}/sync`, { method: "POST" }),
    tickets: (projectId: string, sourceId: string, offset: number): Promise<JiraTicket[]> =>
      apiFetch(
        `/v1/projects/${projectId}/jira/sources/${sourceId}/tickets?limit=${JIRA_TICKETS_PER_PAGE}&offset=${offset}`,
      ),
    remove: (projectId: string, sourceId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/jira/sources/${sourceId}`, { method: "DELETE" }),
  },
  jiraTickets: {
    /** Ids by key, without keys of no ticket that this person can open. */
    byKey: (projectId: string, keys: string[]): Promise<Record<string, string>> =>
      apiFetch(`/v1/projects/${projectId}/jira/ticket-links?${new URLSearchParams(keys.map((key) => ["key", key]))}`),
    get: (projectId: string, ticketId: string): Promise<JiraTicketDetails> =>
      apiFetch(`/v1/projects/${projectId}/jira/tickets/${ticketId}`),
    text: (projectId: string, ticketId: string): Promise<JiraTicketText> =>
      apiFetch(`/v1/projects/${projectId}/jira/tickets/${ticketId}/text`),
  },
  jiraAccount: {
    get: (): Promise<JiraAccount> => apiFetch("/v1/connectors/jira"),
    /** Opened in a popup: starts Atlassian consent. */
    connectUrl: "/v1/connectors/jira/connect",
    disconnect: (): Promise<void> => apiFetch("/v1/connectors/jira", { method: "DELETE" }),
  },
  changes: {
    list: (
      projectId: string,
      opts: {
        fileId?: string;
        decisionsOnly?: boolean;
        beforeNumber?: number | null;
      } = {},
    ): Promise<ProjectChanges> => {
      const qs = new URLSearchParams();
      if (opts.fileId) qs.set("file_id", opts.fileId);
      if (opts.decisionsOnly) qs.set("decisions_only", "true");
      if (opts.beforeNumber) qs.set("before_number", String(opts.beforeNumber));
      const qstr = qs.toString();
      return apiFetch(`/v1/projects/${projectId}/changes${qstr ? `?${qstr}` : ""}`);
    },
    content: (projectId: string, number: number): Promise<ProjectChangeContent> =>
      apiFetch(`/v1/projects/${projectId}/changes/${number}/content`),
    restore: (
      projectId: string,
      number: number,
      expectedSha256: string,
      reason?: string,
    ): Promise<EditableText> =>
      apiFetch(`/v1/projects/${projectId}/changes/${number}/restore`, {
        method: "POST",
        body: JSON.stringify({ expected_sha256: expectedSha256, reason }),
      }),
  },
  fileNotes: {
    list: (projectId: string, fileId: string): Promise<FileNote[]> =>
      apiFetch(`/v1/projects/${projectId}/files/${fileId}/notes`),
    remove: (projectId: string, fileId: string, noteId: string, reason?: string): Promise<void> =>
      apiFetch(
        `/v1/projects/${projectId}/files/${fileId}/notes/${noteId}${
          reason ? `?${new URLSearchParams({ reason })}` : ""
        }`,
        { method: "DELETE" },
      ),
  },
  suggestedUpdates: {
    list: (
      projectId: string,
      opts: { status?: SuggestedUpdateStatus } = {},
    ): Promise<SuggestedUpdate[]> => {
      const qs = new URLSearchParams();
      if (opts.status) qs.set("status", opts.status);
      const qstr = qs.toString();
      return apiFetch(
        `/v1/projects/${projectId}/suggested-updates${qstr ? `?${qstr}` : ""}`,
      );
    },
    get: (projectId: string, suggestedUpdateId: string): Promise<SuggestedUpdate> =>
      apiFetch(`/v1/projects/${projectId}/suggested-updates/${suggestedUpdateId}`),
    preview: (projectId: string, suggestedUpdateId: string): Promise<SuggestedUpdatePreview> =>
      apiFetch(`/v1/projects/${projectId}/suggested-updates/${suggestedUpdateId}/preview`),
    updateStatus: (
      projectId: string,
      suggestedUpdateId: string,
      input: SuggestedUpdateStatusUpdate,
    ): Promise<SuggestedUpdate> =>
      apiFetch(
        `/v1/projects/${projectId}/suggested-updates/${suggestedUpdateId}`,
        { method: "PATCH", body: JSON.stringify(input) },
      ),
    /** `overwriteSha256` settles a conflict for the suggestion, if the file is still the same. */
    apply: (
      projectId: string,
      suggestedUpdateId: string,
      overwriteSha256?: string,
    ): Promise<SuggestedUpdate> =>
      apiFetch(
        `/v1/projects/${projectId}/suggested-updates/${suggestedUpdateId}/apply`,
        { method: "POST", body: JSON.stringify({ overwrite_sha256: overwriteSha256 }) },
      ),
  },
  connectedSources: {
    list: (projectId: string): Promise<ConnectedSource[]> =>
      apiFetch(`/v1/projects/${projectId}/connected-sources`),
    items: (
      projectId: string,
      sourceId: string,
      parentItemId?: string,
    ): Promise<ConnectedSourceBrowser> => {
      const qs = new URLSearchParams();
      if (parentItemId) qs.set("parent_item_id", parentItemId);
      const qstr = qs.toString();
      return apiFetch(
        `/v1/projects/${projectId}/connected-sources/${sourceId}/items${
          qstr ? `?${qstr}` : ""
        }`,
      );
    },
    googleDriveFolders: (
      projectId: string,
      query: GoogleDriveFolderQuery,
    ): Promise<GoogleDriveFolderPage> => {
      const qs = new URLSearchParams({ location: query.location });
      if (query.parentId) qs.set("parent_id", query.parentId);
      if (query.q) qs.set("q", query.q);
      if (query.pageToken) qs.set("page_token", query.pageToken);
      return apiFetch(
        `/v1/projects/${projectId}/connected-sources/google-drive/folders?${qs}`,
      );
    },
    googleDriveStatus: (projectId: string): Promise<{ is_on: boolean }> =>
      apiFetch(`/v1/projects/${projectId}/connected-sources/google-drive/status`),
    /** Opened in a popup: starts Google consent for the folder browser. */
    googleDriveConnectUrl: (projectId: string): string =>
      `/v1/projects/${projectId}/connected-sources/google-drive/connect`,
    /** Ends Drive access that was granted but not used. `keepalive` lets it
     *  finish when the page is closing. */
    cancelGoogleDriveGrant: (projectId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/connected-sources/google-drive/grant`, {
        method: "DELETE",
        keepalive: true,
      }),
    createGoogleDriveSources: (
      projectId: string,
      input: GoogleDriveCreateSourcesInput,
    ): Promise<ConnectedSource[]> =>
      apiFetch(`/v1/projects/${projectId}/connected-sources/google-drive/sources`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
    sync: (projectId: string, sourceId: string): Promise<ConnectedSource> =>
      apiFetch(`/v1/projects/${projectId}/connected-sources/${sourceId}/sync`, {
        method: "POST",
      }),
    /** Uses the Drive access granted in the popup just before. */
    reconnect: (projectId: string, sourceId: string): Promise<ConnectedSource> =>
      apiFetch(`/v1/projects/${projectId}/connected-sources/${sourceId}/reconnect`, {
        method: "POST",
      }),
    ignoreItem: (
      projectId: string,
      sourceId: string,
      itemId: string,
    ): Promise<void> =>
      apiFetch(
        `/v1/projects/${projectId}/connected-sources/${sourceId}/items/${itemId}/ignore`,
        { method: "POST" },
      ),
    restoreItem: (
      projectId: string,
      sourceId: string,
      itemId: string,
    ): Promise<void> =>
      apiFetch(
        `/v1/projects/${projectId}/connected-sources/${sourceId}/items/${itemId}/restore`,
        { method: "POST" },
      ),
    disconnect: (projectId: string, sourceId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/connected-sources/${sourceId}`, {
        method: "DELETE",
      }),
  },
  chats: {
    list: (projectId: string): Promise<Chat[]> =>
      apiFetch(`/v1/projects/${projectId}/chats`),
    get: (projectId: string, chatId: string): Promise<ChatWithMessages> =>
      apiFetch(`/v1/projects/${projectId}/chats/${chatId}`),
    create: (projectId: string, input: CreateChatInput = {}): Promise<Chat> =>
      apiFetch(`/v1/projects/${projectId}/chats`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
    rename: (projectId: string, chatId: string, input: RenameChatInput): Promise<Chat> =>
      apiFetch(`/v1/projects/${projectId}/chats/${chatId}`, {
        method: "PATCH",
        body: JSON.stringify(input),
      }),
    delete: (projectId: string, chatId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/chats/${chatId}`, { method: "DELETE" }),
    sendMessage: (
      projectId: string,
      chatId: string,
      input: SendMessageInput,
    ): Promise<MessagePair> =>
      apiFetch(`/v1/projects/${projectId}/chats/${chatId}/messages`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
    createDraftedFile: (
      projectId: string,
      chatId: string,
      messageId: string,
      eventId: string,
      input: { filename: string; folder_id: string | null },
    ): Promise<ChatMessage> =>
      apiFetch(
        `/v1/projects/${projectId}/chats/${chatId}/messages/${messageId}/drafts/${eventId}`,
        { method: "POST", body: JSON.stringify(input) },
      ),
    checkCitations: (projectId: string, chatId: string, messageId: string): Promise<ChatMessage> =>
      apiFetch(`/v1/projects/${projectId}/chats/${chatId}/messages/${messageId}/citation-checks`, { method: "POST" }),
    stopGeneration: (projectId: string, chatId: string, requestId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/chats/${chatId}/requests/${requestId}/stop`, {method: "POST"}),
    streamMessage: streamMessage,
  },
  folders: {
    list: (projectId: string): Promise<Folder[]> =>
      apiFetch(`/v1/projects/${projectId}/folders`),
    create: (projectId: string, input: CreateFolderInput): Promise<Folder> =>
      apiFetch(`/v1/projects/${projectId}/folders`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
    rename: (
      projectId: string,
      folderId: string,
      input: RenameFolderInput,
    ): Promise<Folder> =>
      apiFetch(`/v1/projects/${projectId}/folders/${folderId}`, {
        method: "PATCH",
        body: JSON.stringify(input),
      }),
    delete: (projectId: string, folderId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/folders/${folderId}`, {
        method: "DELETE",
      }),
    archive: (projectId: string, folderId: string): Promise<Folder> =>
      apiFetch(`/v1/projects/${projectId}/folders/${folderId}/archive`, {
        method: "POST",
      }),
    restore: (projectId: string, folderId: string): Promise<Folder> =>
      apiFetch(`/v1/projects/${projectId}/folders/${folderId}/restore`, {
        method: "POST",
      }),
  },
  members: {
    list: (projectId: string): Promise<Member[]> =>
      apiFetch(`/v1/projects/${projectId}/members`),
    add: (projectId: string, input: AddMemberInput): Promise<Member> =>
      apiFetch(`/v1/projects/${projectId}/members`, {
        method: "POST",
        body: JSON.stringify(input),
      }),
    remove: (projectId: string, userId: string): Promise<void> =>
      apiFetch(`/v1/projects/${projectId}/members/${userId}`, { method: "DELETE" }),
    resendInvite: (
      projectId: string,
      userId: string,
    ): Promise<{ activation_url: string }> =>
      apiFetch(`/v1/projects/${projectId}/members/${userId}/resend-invite`, {
        method: "POST",
      }),
  },
  oauth: {
    getConsentRequest: (requestId: string): Promise<OAuthConsentRequest> =>
      apiFetch(`/v1/oauth/requests/${requestId}`),
    approveConsentRequest: (
      requestId: string,
      projectId: string,
      scopes: string[],
    ): Promise<OAuthRedirect> =>
      apiFetch(`/v1/oauth/requests/${requestId}/approve`, {
        method: "POST",
        body: JSON.stringify({ project_id: projectId, scopes }),
      }),
    denyConsentRequest: (requestId: string): Promise<OAuthRedirect> =>
      apiFetch(`/v1/oauth/requests/${requestId}/deny`, { method: "POST" }),
    connectedApps: (): Promise<OAuthConnectedApp[]> =>
      apiFetch("/v1/oauth/connected-apps"),
    revokeConnectedApp: (id: string): Promise<void> =>
      apiFetch(`/v1/oauth/connected-apps/${id}`, { method: "DELETE" }),
  },
};

/**
 * POST a message to the streaming endpoint and yield SSE events as they arrive.
 *
 * Uses fetch + ReadableStream because EventSource is GET-only. The framing is
 * a small subset of SSE: blank-line-separated blocks, each with one `event:`
 * line and one `data:` JSON line.
 *
 * Pass an AbortSignal to stop reading; note the server intentionally keeps
 * generating + persisting the assistant message even after the client aborts,
 * so the answer lands in the DB regardless.
 */
async function* streamMessage(
  projectId: string,
  chatId: string,
  input: SendMessageInput,
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const res = await fetch(
    `/v1/projects/${projectId}/chats/${chatId}/messages/stream`,
    {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(input),
      signal,
    },
  );
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, body);
  }
  if (!res.body) {
    throw new ApiError(0, null, "streaming response had no body");
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let terminal = false;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      // SSE blocks are separated by a blank line ("\n\n"). Anything after the
      // last separator is a partial block we'll combine with the next chunk.
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() ?? "";
      for (const block of blocks) {
        const ev = parseSseBlock(block);
        if (ev) {
          if (ev.event === "assistant" || ev.event === "error") terminal = true;
          yield ev;
        }
      }
    }
    if (!terminal) throw new ApiError(0, null, "The connection ended before the answer finished.");
  } finally {
    // Release the reader so the underlying connection can be reclaimed even
    // when the consumer stops iterating early.
    reader.releaseLock();
  }
}

function parseSseBlock(block: string): StreamEvent | null {
  let event = "";
  let data = "";
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice("event:".length).trim();
    else if (line.startsWith("data:")) data += line.slice("data:".length).trim();
  }
  if (!event || !data) return null;
  try {
    return { event, data: JSON.parse(data) } as StreamEvent;
  } catch {
    return null;
  }
}

export const avatarApi = {
  update: (path: string, file?: File) => {
    const body = new FormData();
    if (file) body.append('file', file);
    return apiFetch<{avatar_url: string | null}>(path, {method: file ? 'POST' : 'DELETE', body: file ? body : undefined});
  },
};
