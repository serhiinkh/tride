import os
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Names from before 0.6.0 and what replaced them. Ignoring them could send the text of a private
# server to Gemini, the default, so Tride refuses to start with them.
_OLD_NAMES = {
    "LLM_PROVIDER": "BASE_MODEL",
    "GEMINI_LLM_MODEL": "BASE_MODEL",
    "OPENAI_LLM_MODEL": "BASE_MODEL",
    "EMBEDDING_PROVIDER": "EMBEDDING_MODEL",
    "GEMINI_EMBED_MODEL": "EMBEDDING_MODEL",
    "OPENAI_EMBED_MODEL": "EMBEDDING_MODEL",
    "CHAT_DECISION_MODEL": "DECISION_MODEL",
    "OPENAI_LLM_BASE_URL": "CUSTOM_BASE_URL",
    "OPENAI_LLM_API_KEY": "CUSTOM_API_KEY",
    "OPENAI_LLM_AUTH_MODE": "CUSTOM_GOOGLE_AUTH",
    "OPENAI_EMBED_BASE_URL": "CUSTOM_EMBEDDING_BASE_URL",
    "OPENAI_EMBED_API_KEY": "CUSTOM_EMBEDDING_API_KEY",
    "OPENAI_EMBED_AUTH_MODE": "CUSTOM_GOOGLE_AUTH",
}


_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class MissingSecretsError(RuntimeError):
    """Raised at startup when Tride is reachable by others but has no secrets."""


class Settings(BaseSettings):
    # An error would show the values otherwise, with keys and passwords, and end up in the logs.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    # core
    database_url: str = "postgresql+psycopg://tride:tride@localhost:15432/tride"
    cloud_sql_connection_name: str = ""
    database_name: str = "tride"
    database_user: str = ""
    database_pool_size: int = 5
    database_max_overflow: int = 10
    database_pool_recycle_seconds: int = 3300
    max_file_bytes: int = 50 * 1024 * 1024
    # Hard cap on the parsed text size of a single document. Bytes-on-disk
    # ≠ word count: a 1MB CSV can hold 100K+ rows, each a chunk-candidate,
    # which puts the HybridChunker into a tokenizer death-march. Documents
    # over this limit fail fast in the worker before any embedding cost.
    max_doc_words: int = 200_000

    # logging
    log_level: str = "INFO"
    log_format: Literal["text", "json"] = "text"
    # The commit of this code, set when the image is built. Ends in -dirty with local changes.
    tride_commit: str = ""

    # Models. engine/model_choice.py lists them with their providers. An empty DECISION_MODEL
    # uses the provider of the base model, and "off" stops using one. It routes chat messages,
    # checks citations and finds connections between documents.
    base_model: str = "gemini-4-hydrogen"
    embedding_model: str = "gemini-embedding-001"
    decision_model: str = ""

    gemini_api_key: str = ""
    openai_api_key: str = Field(default="", repr=False)
    openai_base_url: str = "https://api.openai.com/v1"
    ollama_base_url: str = ""
    # A server of your own with an OpenAI-compatible API, such as vLLM. The embedding model can
    # have its own address. With Google auth, Tride signs in to Cloud Run as its own account.
    custom_base_url: str = ""
    custom_api_key: str = Field(default="", repr=False)
    custom_embedding_base_url: str = ""
    custom_embedding_api_key: str = Field(default="", repr=False)
    custom_google_auth: bool = False
    # How much Gemini thinks before it writes a normal chat answer. Thinking is billed as
    # output. Empty uses the model's default. Thinking mode ignores this.
    chat_thinking_level: Literal["", "low", "medium", "high"] = "low"
    vertex_ai_project: str = ""
    vertex_ai_location: str = "us-central1"
    # Gemini 4 has no single-region endpoints, while the embedding model has only
    # those. Empty picks "eu", "us" or "global" from vertex_ai_location.
    vertex_ai_llm_location: str = ""

    # Optional OpenAI-compatible gateway, for ALL generation and embedding calls.
    # Model IDs are gateway aliases, independent of the direct-provider settings.
    llm_gateway: str = ""
    llm_gateway_api_key: str = Field(default="", repr=False)
    llm_gateway_chat_model: str = ""
    llm_gateway_embedding_model: str = ""
    llm_gateway_adapter: Literal["openai_compat", "litellm"] = "openai_compat"

    @field_validator("queue_backend", mode="before")
    @classmethod
    def _redis_is_gone(cls, value):
        # `.env` files from before 0.3.0 still name it.
        return "postgres" if value == "redis" else value

    @model_validator(mode="before")
    @classmethod
    def _old_names_are_refused(cls, values):
        saved = {**dotenv_values(".env"), **os.environ}
        old = [name for name in _OLD_NAMES if (saved.get(name) or "").strip()]
        if old:
            changes = ", ".join(f"{name} is now {_OLD_NAMES[name]}" for name in old)
            raise ValueError(f"These settings have new names: {changes}. See Model Providers.")
        return values

    @model_validator(mode="after")
    def validate_gateway(self) -> "Settings":
        self.llm_gateway = self.llm_gateway.strip()
        if not self.llm_gateway:
            return self
        parsed = urlsplit(self.llm_gateway)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "LLM_GATEWAY must be an HTTP(S) API base URL without credentials, query, or fragment"
            )
        self.llm_gateway = self.llm_gateway.rstrip("/")
        self.llm_gateway_chat_model = self.llm_gateway_chat_model.strip()
        self.llm_gateway_embedding_model = self.llm_gateway_embedding_model.strip()
        if not self.llm_gateway_chat_model or not self.llm_gateway_embedding_model:
            raise ValueError(
                "LLM_GATEWAY requires LLM_GATEWAY_CHAT_MODEL and LLM_GATEWAY_EMBEDDING_MODEL"
            )
        return self

    # backends
    queue_backend: Literal["postgres", "pubsub"] = "postgres"
    # When set, only this email is allowed to bootstrap the first admin via the
    # open-register window (users table empty). Used in cloud to pin the
    # admin slot when IAP allows many users (e.g. a whole domain). Unset
    # in local dev → first-registrant-wins, which is fine on localhost.
    bootstrap_admin_email: str = ""

    # browser session JWT (set JWT_SECRET in env for stable sessions across restarts)
    jwt_secret: str = ""
    jwt_expiry_minutes: int = 60 * 24 * 7  # one week
    jwt_cookie_name: str = "session"
    jwt_cookie_secure: bool = False  # flip to True behind HTTPS

    # Base URL of the web UI (used for invitation links). In dev the Vite
    # server lives at :15173 and proxies /v1 to the API; in prod set this to
    # the public app origin. (Tride uses the `1xxxx` port scheme — see
    # docs/PORTS.md.)
    #
    # Accepts BOTH `WEB_URL` (the local-dev convention shared with the
    # Vite config) and `WEB_BASE_URL` (the cloud-deploy convention used
    # by Terraform). First match wins; default is the dev URL.
    web_base_url: str = Field(
        default="http://localhost:15173",
        validation_alias=AliasChoices("WEB_BASE_URL", "WEB_URL"),
    )
    api_base_url: str = Field(
        default="http://localhost:18000",
        validation_alias=AliasChoices("API_BASE_URL", "API_URL"),
    )

    # local backends
    local_storage_dir: str = "./data/files"

    # gcp backends
    gcs_bucket: str = ""
    pubsub_project: str = ""
    pubsub_topic: str = "tride-jobs"
    gcp_project_id: str = ""

    # Number of the Google Cloud project whose Identity-Aware Proxy (IAP) stands in front of
    # the app. When set, people sign in with the account that IAP checked, without a password.
    iap_project_number: str = ""

    # Sign-in with an identity provider (OpenID Connect). A provider is enabled
    # when its client ID and secret are set. Only emails that already have an
    # account or a pending invitation can sign in. Use OAuth clients separate
    # from the Drive connector (decision D-042).
    oidc_google_client_id: str = ""
    oidc_google_client_secret: str = ""
    # Microsoft Entra ID is restricted to one tenant: a tenant ID (GUID) is
    # required, and "common" or "organizations" are rejected.
    oidc_microsoft_client_id: str = ""
    oidc_microsoft_client_secret: str = ""
    oidc_microsoft_tenant_id: str = ""

    # connectors
    connector_token_secret: str = ""
    google_drive_client_id: str = ""
    google_drive_client_secret: str = ""
    google_drive_redirect_uri: str = ""
    # Counts from the end of a sync, so 50 means about every hour. Changes in Google Drive start a
    # sync sooner. This one finds what they missed.
    google_drive_sync_interval_minutes: int = 50

    # Finds what the sections of documents say about each other. Costs model requests.
    document_connections: bool = True

    # Cloud Pub/Sub push receiver mode. When enabled, the FastAPI app only
    # exposes internal job endpoints and does not mount browser/API/MCP routes.
    internal_jobs_only: bool = False

    # Agent service mode. The app serves only MCP and the OAuth routes that agents call
    # themselves, so this service can be public while the rest stays behind a login.
    agents_only: bool = False
    # Any agent may register itself. Without it, agents use a built-in client ID
    # (api/auth/agent_clients.py).
    mcp_open_registration: bool = True

    # Remote Docling parse service. Required for ingestion. Local dev points to
    # Docker Compose; cloud points to the private parse Cloud Run service.
    parse_service_url: str = ""

    def runs_locally(self) -> bool:
        """True while people reach both the app and the API on this computer only."""
        hosts = (urlsplit(url).hostname for url in (self.web_base_url, self.api_base_url))
        return all(host in _LOOPBACK_HOSTS for host in hosts)

    def require_secrets(self, *, sessions: bool) -> None:
        """Refuse to start without secrets, except locally. Without them, stored
        Google Drive access is encrypted with a key that is public in this code
        (D-064). `sessions` is for processes that sign people in."""
        if self.runs_locally():
            return
        missing = []
        if sessions and not self.jwt_secret.strip():
            missing.append("JWT_SECRET")
        if not (self.connector_token_secret.strip() or self.jwt_secret.strip()):
            missing.append("CONNECTOR_TOKEN_SECRET")
        if missing:
            raise MissingSecretsError(
                f"Set {' and '.join(missing)} before starting Tride. They may only be empty "
                "when WEB_URL and API_URL point to this computer. "
                "Create a value with: openssl rand -hex 32"
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
