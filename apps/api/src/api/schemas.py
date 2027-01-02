from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, ConfigDict, field_validator

from api.dto.usage import Activity
from api.slug import PROJECT_SLUG_PATTERN


# --- Auth (browser sessions) ---


class RegisterRequest(BaseModel):
    """Bootstrap-only direct registration (first user becomes admin)."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    name: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    avatar_url: str | None = None
    id: UUID
    email: EmailStr
    name: str | None
    is_admin: bool
    created_at: datetime


class SignInProviderOut(BaseModel):
    """An identity provider the login page can offer (decision D-041).
    `start_url` begins the sign-in redirect."""

    id: str
    label: str
    start_url: str


class RegistrationStatusOut(BaseModel):
    """Tells the web UI whether `/v1/auth/register` is open or invite-only.

    `bootstrap` is True iff zero users exist; the next `register` call will be
    accepted and the resulting user becomes admin."""

    bootstrap: bool


class InvitationOut(BaseModel):
    """Public view of a pending invitation: enough for the activation form to
    confirm the email but never reveals other account fields."""

    email: EmailStr


class ActivateRequest(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=200)
    name: str | None = None


# --- Projects ---


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    slug: str | None = Field(
        default=None,
        min_length=3,
        max_length=64,
        pattern=PROJECT_SLUG_PATTERN,
    )
    description: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    knowledge_review_interval_days: int | None = Field(default=None, ge=0, le=365)


class ProjectOut(BaseModel):
    avatar_url: str | None = None
    id: UUID
    name: str
    slug: str
    description: str | None
    created_by_user_id: UUID
    knowledge_review_interval_days: int
    knowledge_review_last_run_at: datetime | None
    created_at: datetime
    your_role: str | None = None  # populated for routes that know the requester's role


# --- Model usage ---


class UsageMetricsOut(BaseModel):
    request_count: int
    successful_count: int
    failed_count: int
    cancelled_count: int
    usage_available_count: int
    cost_available_count: int
    cost_missing_usage_count: int
    cost_missing_pricing_count: int
    cost_failed_request_count: int
    total_tokens: int | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: Decimal | None
    avg_latency_ms: float | None


class ModelUsageOut(UsageMetricsOut):
    provider: str
    model: str
    route: str
    kind: str


class ActivityUsageOut(UsageMetricsOut):
    activity: Activity


class UsageReportOut(BaseModel):
    period_start: datetime
    period_end: datetime
    totals: UsageMetricsOut
    models: list[ModelUsageOut]
    activities: list[ActivityUsageOut]


class UsageProjectOut(BaseModel):
    id: UUID
    name: str


class FailedJobOut(BaseModel):
    id: str
    task: str
    project_name: str | None
    tries: int
    failed_at: datetime
    # The details can name a file that the admin may not see, so they stay in the server log.
    reason: Literal["worker_stopped", "no_answer", "other"]


class ModelStateOut(BaseModel):
    kind: Literal["generation", "embedding", "decision"]
    model: str
    last_request_at: datetime
    failing: bool
    failures: int = Field(description="Failed requests since the last one that worked.")
    failing_since: datetime | None
    reason: Literal["access", "limit", "not_found", "other"] | None
    no_residency: bool = Field(
        description="Google does not promise yet where it processes requests to this model."
    )


class ModelOptionOut(BaseModel):
    value: str
    model: str = Field(description="`off` for no decision model.")
    provider: str | None


class RoleChoiceOut(BaseModel):
    role: Literal["base", "decision"]
    chosen: str | None = Field(description="None when the server setting counts.")
    problem: Literal["unknown", "no_key"] | None = Field(
        description="Why the chosen model cannot be used. The server setting counts then."
    )
    server_setting: ModelOptionOut
    options: list[ModelOptionOut]


class RoleChoiceIn(BaseModel):
    model: str | None = Field(
        max_length=255, description="The value of an option, or None for the server setting."
    )


class OldVectorsOut(BaseModel):
    id: int
    model: str
    texts: int
    deleting: bool


class EmbeddingStatusOut(BaseModel):
    state: Literal["current", "waiting", "preparing", "stopped"] = Field(
        description="`waiting`: another model is in the settings and nothing was started. "
        "`stopped`: the work failed several times and has to be started again."
    )
    model: str = Field(description="The model that search uses.")
    next_model: str | None
    texts: int = Field(description="Parts of documents and tickets that search can find.")
    ready: int = Field(description="How many of them the next model has prepared.")
    estimated_tokens: int | None
    estimated_cost_usd: str | None = Field(description="None when the price is not known.")
    seconds_left: int | None
    old: list[OldVectorsOut] = Field(description="Vectors that search does not use.")


class SystemStatusOut(BaseModel):
    commit: str | None = Field(description="The commit that the running code comes from.")
    local_changes: bool
    waiting: int
    running: int
    longest_wait_seconds: int
    worker_missing: bool
    failed_count: int
    failed: list[FailedJobOut]


# --- Members ---


class MemberInvite(BaseModel):
    """Add `email` to a project. Always invited as `member` for now — owners can
    promote later. If no user has this email, one is created on the fly and an
    activation link is returned in the response."""

    email: EmailStr


class MemberOut(BaseModel):
    avatar_url: str | None = None
    project_id: UUID
    user_id: UUID
    email: EmailStr
    name: str | None
    role: str
    added_at: datetime
    is_pending: bool = False
    # Only set when this response is for a newly-invited user (POST /members
    # auto-created the account). The activation URL the admin can copy/share
    # while we don't have email delivery wired up. Cleared on subsequent GETs.
    activation_url: str | None = None


class ResendInviteOut(BaseModel):
    activation_url: str


# --- Folders ---


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_folder_id: UUID | None = None


class FolderRename(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class FolderOut(BaseModel):
    id: UUID
    project_id: UUID
    parent_folder_id: UUID | None
    name: str
    path: str
    display_path: str = "/"
    created_at: datetime
    updated_at: datetime
    archived_at: datetime | None = None


# --- Chat ---


class ChatCreate(BaseModel):
    title: str | None = Field(default=None, max_length=255)


class ChatRename(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class ChatOut(BaseModel):
    id: UUID
    project_id: UUID
    user_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class CitationCheckOut(BaseModel):
    marker: int
    supported: bool
    quote: str | None = None


class CitationOut(BaseModel):
    chunk_id: UUID
    # A part of a Jira ticket has a `ticket_id` and no file.
    file_id: UUID | None = None
    store_file_id: UUID | None = None
    ticket_id: UUID | None = None
    filename: str
    folder_path: str = "/"
    page_no: int | None
    dates: str | None = None
    content: str
    score: float
    checks: list[CitationCheckOut] | None = None


class ToolResultItemOut(BaseModel):
    kind: Literal["passage", "file", "folder"]
    title: str
    file_id: UUID | None = None
    ticket_id: UUID | None = None
    excerpt: str = ""
    path: str | None = None
    source: CitationOut | None = None
    source_truncated: bool = False


class SuggestedUpdateRefOut(BaseModel):
    """A suggested update shown in an answer. Read its state from the suggested update."""

    suggested_update_id: UUID
    file_id: UUID
    filename: str
    title: str
    lines_added: int
    lines_removed: int


class FileProposalOut(SuggestedUpdateRefOut):
    """A file change prepared in this answer."""

    patch: str


class FileDraftOut(BaseModel):
    """A new file prepared in this answer. Nothing is saved until the person creates it."""

    filename: str
    folder_id: UUID | None = None
    folder_path: str = "/"
    content: str
    created_file_id: UUID | None = None


class ToolResultOut(BaseModel):
    items: list[ToolResultItemOut] = Field(default_factory=list)
    total: int = Field(default=0, ge=0)
    proposal: FileProposalOut | None = None
    draft: FileDraftOut | None = None
    suggestions: list[SuggestedUpdateRefOut] = Field(default_factory=list)


class ToolEventOut(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = {}
    summary: str
    result: ToolResultOut | None = None


class ChatMessageOut(BaseModel):
    status: Literal["completed", "stopped"] = "completed"
    id: UUID
    chat_id: UUID
    role: str
    content: str
    citations: list[CitationOut] | None = None
    tool_events: list[ToolEventOut] | None = None
    created_at: datetime


class ChatWithMessagesOut(BaseModel):
    chat: ChatOut
    messages: list[ChatMessageOut]


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1, max_length=10_000)
    # "standard" runs the agent normally; "thinking" enables Gemini's
    # extended-reasoning mode (dynamic thinking budget) and surfaces the
    # model's thoughts via streaming `thought` events. Default keeps
    # latency low for trivial questions.
    mode: Literal["standard", "thinking"] = "standard"
    # Edit-and-resend: when set, the chat is truncated from this user
    # message id (inclusive — the original turn AND its assistant reply
    # are deleted) before `content` runs as a fresh user turn. Lets the
    # UI implement "edit a prior message + regenerate the reply" in a
    # single round trip. Must reference a user-role message in this chat.
    replace_from_message_id: UUID | None = None
    # Stable user-turn identity. Retrying a completed request replays its answer.
    request_id: UUID | None = None


class CreateDraftedFile(BaseModel):
    """The name and folder the person chose. The text is the one shown in the answer."""

    filename: str = Field(min_length=1, max_length=512)
    folder_id: UUID | None = None


class MessagePairOut(BaseModel):
    user: ChatMessageOut
    assistant: ChatMessageOut


# --- Files (attachments embedded inline) ---


class ChunkingStrategy(BaseModel):
    type: str = "auto"
    max_tokens: int | None = None
    merge_peers: bool = True


class AttachmentOut(BaseModel):
    id: UUID
    store_id: UUID
    status: str
    attributes: dict[str, Any]
    chunking_strategy: dict[str, Any]
    pending_chunk_count: int | None
    error: str | None
    summary: str | None = None
    label: str | None = None
    summary_error: str | None = None
    created_at: datetime
    completed_at: datetime | None


class FileOut(BaseModel):
    id: UUID
    project_id: UUID
    folder_id: UUID | None = None
    folder_path: str = "/"
    folder_display_path: str = "/"
    filename: str
    mime_type: str
    byte_size: int
    sha256: str
    source_type: str = "direct_upload"
    source_provider: str | None = None
    external_id: str | None = None
    created_at: datetime
    archived_at: datetime | None = None
    attachments: list[AttachmentOut]
    tags: list[str] = Field(default_factory=list)
    document_kind: str | None = None
    note_count: int = 0
    is_public: bool = Field(
        default=False, description="Whether anyone with the link can open it in Google Drive."
    )


class FileAttributesUpdate(BaseModel):
    attributes: dict[str, Any]


class FileMetadataUpdate(BaseModel):
    filename: str | None = Field(default=None, min_length=1, max_length=512)
    folder_id: UUID | None = None


class ExtractedTextOut(BaseModel):
    content: str
    next_offset: int | None


class EditableTextOut(BaseModel):
    content: str
    sha256: str


class EditableTextUpdate(BaseModel):
    content: str
    expected_sha256: str = Field(min_length=64, max_length=64)
    reason: str | None = Field(default=None, max_length=2000)


# --- Connected Sources ---


class GoogleDriveFolderOut(BaseModel):
    id: str
    name: str
    # False for files, listed for context and never selectable.
    is_folder: bool = True
    # True for a shared drive listed at the top of "Shared drives".
    shared_drive: bool = False


class GoogleDriveFolderPageOut(BaseModel):
    folders: list[GoogleDriveFolderOut]
    next_page_token: str | None = None


class GoogleDriveFolderSelection(BaseModel):
    id: str = Field(min_length=1, max_length=512)
    name: str | None = Field(default=None, max_length=512)


class GoogleDriveCreateSourcesRequest(BaseModel):
    folders: list[GoogleDriveFolderSelection] = Field(min_length=1, max_length=25)


class GoogleDriveAppOut(BaseModel):
    status: Literal["not_set_up", "on", "off"]
    managed_by_server: bool = Field(
        description="Set in the server configuration, so it cannot be changed here."
    )
    client_id: str
    redirect_uri: str = Field(description="The redirect address that the Google client needs.")
    connected_folders: int = Field(description="Folders in all projects that use this app.")


class GoogleClientCheckOut(BaseModel):
    problem: Literal["refused", "unreadable"] | None = Field(
        description="`refused` by Google, or the saved secret is `unreadable`."
    )


class GoogleGroupsOut(BaseModel):
    """Whether Tride can read who is in the groups that connected files are shared with."""

    status: Literal["not_connected", "connected", "error"]
    account_email: str | None = None
    last_error: str | None = None
    checked_at: datetime | None = None
    groups: int = Field(description="Groups that connected files are shared with.")
    unreadable_groups: int = Field(description="Groups that Google does not show to the account.")


class GoogleDriveAppUpdate(BaseModel):
    enabled: bool
    client_id: str = Field(min_length=1, max_length=255)
    client_secret: str | None = Field(
        default=None, max_length=500, description="Empty to keep the saved one."
    )


class JiraAppOut(BaseModel):
    status: Literal["not_set_up", "on", "off"]
    client_id: str
    redirect_uri: str = Field(description="The callback address that the Atlassian app needs.")
    connected_accounts: int = Field(description="People who connected their account.")


class JiraAppUpdate(BaseModel):
    enabled: bool
    client_id: str = Field(min_length=1, max_length=255)
    client_secret: str | None = Field(
        default=None, max_length=500, description="Empty to keep the saved one."
    )


class JiraAccountOut(BaseModel):
    """The Jira account of the person who asks."""

    is_on: bool = Field(description="Whether an administrator turned Jira on.")
    status: Literal["not_connected", "connected", "error"]
    name: str | None = None
    sites: list[str]
    last_error: str | None = None


class JiraSourceOut(BaseModel):
    id: UUID
    key: str
    name: str
    site_name: str
    url: str
    status: Literal["syncing", "active", "error"]
    last_error: str | None = None
    last_sync_at: datetime | None = None
    ticket_count: int = Field(description="Tickets that the caller can see.")
    can_remove: bool = Field(description="Whether the caller may remove it from the project.")


class JiraSourcesOut(BaseModel):
    is_on: bool = Field(description="Whether an administrator turned Jira on.")
    needs_account: bool = Field(
        description="The project uses Jira, and the caller has to connect an account to see it."
    )
    sources: list[JiraSourceOut]


class JiraProjectOut(BaseModel):
    site_id: str
    site_name: str
    id: str
    key: str
    name: str
    is_added: bool


class JiraProjectChoice(BaseModel):
    site_id: str = Field(pattern=r"^[A-Za-z0-9-]{1,64}$")
    id: str = Field(pattern=r"^[0-9]{1,20}$")


class JiraProjectsAdd(BaseModel):
    projects: list[JiraProjectChoice] = Field(min_length=1, max_length=25)


class JiraTicketOut(BaseModel):
    id: UUID
    title: str
    summary: str
    status: str | None = None
    url: str | None = None
    updated_at: datetime | None = None


class JiraConnectionOut(BaseModel):
    """Another ticket or a file that belongs to a ticket. The caller can open it."""

    kind: str
    outgoing: bool = Field(description="Whether this ticket says it about the other one.")
    title: str
    ticket_id: UUID | None = None
    file_id: UUID | None = None


class JiraTicketPageOut(BaseModel):
    ticket: JiraTicketOut
    source_id: UUID
    source_name: str
    labels: list[str]
    summary: str | None = Field(
        default=None, description="Markdown. None for a ticket with only a title."
    )
    summary_is_coming: bool
    description: str = Field(description="Markdown, as of the last sync.")
    connections: list[JiraConnectionOut]


class JiraCommentOut(BaseModel):
    author: str
    text: str
    created_at: datetime | None = None


class JiraTicketTextOut(BaseModel):
    """As Jira has it now."""

    ticket: JiraTicketOut
    labels: list[str]
    summary_is_coming: bool = Field(
        description="The saved summary is older than this text, and a new one is being written."
    )
    description: str = Field(description="Markdown.")
    comments: list[JiraCommentOut]
    has_more_comments: bool


class GoogleDriveStatusOut(BaseModel):
    is_on: bool


class ConnectedSourceOut(BaseModel):
    id: UUID
    project_id: UUID
    provider: str
    display_name: str
    status: str
    root_external_id: str | None = None
    root_name: str | None = None
    scopes: list[str]
    last_sync_at: datetime | None = None
    next_sync_at: datetime | None = None
    last_error: str | None = None
    in_files: bool = Field(
        default=True, description="Whether it holds files that the caller can see."
    )
    can_disconnect: bool = Field(description="Whether the caller may disconnect this source.")
    can_reconnect: bool = Field(
        description="Whether the source stopped syncing and the caller may reconnect it."
    )
    created_at: datetime
    updated_at: datetime


class ConnectedSourceItemOut(BaseModel):
    id: UUID
    connected_source_id: UUID
    project_id: UUID
    file_id: UUID | None = None
    item_type: Literal["folder", "file"] | str
    external_id: str
    parent_external_id: str | None = None
    name: str
    display_path: str
    provider_mime_type: str | None = None
    content_mime_type: str | None = None
    sync_status: str
    last_error: str | None = None
    trashed: bool
    ignored_at: datetime | None = None
    ignored_by_user_id: UUID | None = None
    provider_metadata: dict[str, Any]
    last_seen_at: datetime | None = None
    last_synced_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ConnectedSourceFileEntryOut(BaseModel):
    item: ConnectedSourceItemOut
    file: FileOut


class ConnectedSourceBrowserOut(BaseModel):
    source: ConnectedSourceOut
    current_folder: ConnectedSourceItemOut | None = None
    breadcrumbs: list[ConnectedSourceItemOut]
    folders: list[ConnectedSourceItemOut]
    file_entries: list[ConnectedSourceFileEntryOut] = []
    files: list[FileOut]


# --- Suggested Updates ---


SuggestedUpdateStatus = Literal["open", "resolved", "dismissed"]


class SuggestedUpdateCreate(BaseModel):
    target_file_id: UUID
    title: str = Field(min_length=1, max_length=255)
    patch: str = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=10_000)
    citations: list[dict[str, Any]] = Field(default_factory=list)


class SuggestedUpdateStatusUpdate(BaseModel):
    status: SuggestedUpdateStatus
    reason: str | None = Field(default=None, max_length=2000)


class SuggestedUpdateOut(BaseModel):
    id: UUID
    project_id: UUID
    target_file_id: UUID
    target_file_sha256: str
    status: SuggestedUpdateStatus
    title: str
    patch: str | None = None
    reason: str | None = None
    citations: list[dict[str, Any]]
    source_client_id: str | None = None
    source_user_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    status_changed_at: datetime | None = None


class SuggestedUpdatePreviewOut(BaseModel):
    state: Literal["ready", "conflict", "invalid", "read_only"]
    before: str | None = None
    after: str | None = None
    sha256: str | None = None


class FileNoteOut(BaseModel):
    id: UUID
    title: str
    old_text: str
    new_text: str
    reason: str | None = None
    created_by_name: str | None = None
    created_at: datetime
    file_changed_since: bool


class SuggestedUpdateApply(BaseModel):
    # Settles a conflict in favour of the suggestion, if the file still has this hash.
    overwrite_sha256: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")


# --- Change history ---


class ProjectChangeOut(BaseModel):
    number: int
    file_id: UUID
    filename: str
    action: str
    # web, agent, sync or unknown. An agent used the person's access, which is
    # not proof that the person approved.
    via: str
    actor_user_id: UUID | None = None
    actor_name: str | None = None
    client_name: str | None = None
    reason: str | None = None
    suggested_update_id: UUID | None = None
    proposal_title: str | None = None
    proposal_rationale: str | None = None
    proposed_by_name: str | None = None
    after_sha256: str | None = None
    has_content: bool
    details: dict[str, Any]
    created_at: datetime


class ProjectChangesOut(BaseModel):
    changes: list[ProjectChangeOut]
    # Pass as `before_number` for the next, older page. Null on the last page.
    next_before_number: int | None = None


class ProjectChangeContentOut(BaseModel):
    # Null when there was no earlier content, or history does not have it.
    before: str | None = None
    after: str
    before_missing: bool


class ProjectChangeRestore(BaseModel):
    expected_sha256: str = Field(min_length=64, max_length=64)
    reason: str | None = Field(default=None, max_length=2000)


# --- Search / Query ---


class SearchRequest(BaseModel):
    query: str
    top_k: int = Field(default=5, ge=1, le=100)
    score_threshold: float = 0.0
    filter: dict[str, Any] | None = None


class HitOut(BaseModel):
    chunk_id: UUID
    store_file_id: UUID
    store_id: UUID
    file_id: UUID
    content: str
    page_no: int | None
    score: float
    vector_rank: int | None
    lexical_rank: int | None


class SearchResponse(BaseModel):
    hits: list[HitOut]


class PromptDebug(BaseModel):
    system: str
    user: str


class QueryRequest(BaseModel):
    query: str
    hits: list[HitOut]
    include_prompt: bool = False


class QueryResponse(BaseModel):
    answer: str
    prompt: PromptDebug | None = None


# --- Chunk preview ---


class ChunkOut(BaseModel):
    id: UUID
    store_file_id: UUID
    store_id: UUID
    file_id: UUID
    ordinal: int
    page_no: int | None
    content: str


class AvatarOut(BaseModel):
    avatar_url: str | None


class ProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value):
        return value.strip() if isinstance(value, str) else value


# --- Project brief (empty chat onboarding) ---


class BriefLabelOut(BaseModel):
    label: str
    count: int


class ProjectBriefOut(BaseModel):
    # empty: no files. pending: files exist but none are summarized yet.
    # ready: overview + questions present. unavailable: generation failed
    # and no earlier brief exists.
    status: Literal["empty", "pending", "ready", "unavailable"]
    file_count: int
    ready_file_count: int
    labels: list[BriefLabelOut] = []
    # What the files are about, in a few words. Null means show the project name.
    title: str | None = None
    overview: str | None = None
    questions: list[str] = []
    generated_at: datetime | None = None
    # True when the brief predates the current files because regeneration failed.
    stale: bool = False
