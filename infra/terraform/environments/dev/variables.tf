variable "project_id" {
  type = string
}

variable "paused" {
  description = "When true, stops Cloud SQL (data preserved, storage still billed). Saves most of the idle cost. Toggle with: terraform apply -var paused=true"
  type        = bool
  default     = false
}

variable "parse_image_tag" {
  description = "Initial Docker image tag for the parse service. Make deploy targets update Cloud Run images outside Terraform."
  type        = string
  default     = "latest"
}

variable "region" {
  description = "Region for the services, database, files and embeddings. Pick one in the EU, for example europe-west1, to keep them there."
  type        = string
  default     = "us-central1"
}

variable "database_tier" {
  description = "Cloud SQL machine type. The default has 2 vCPUs and 8 GB. Shared-core types such as db-g1-small are only for short trials."
  type        = string
  default     = "db-custom-2-8192"
}

variable "database_high_availability" {
  description = "Keep a standby database in a second zone. Doubles the price of the instance."
  type        = bool
  default     = false
}

variable "deletion_protection" {
  description = "Refuse to delete the database, and the file bucket while it holds files. Set to false and apply before terraform destroy."
  type        = bool
  default     = true
}

variable "env" {
  type    = string
  default = "dev"
}

variable "jwt_secret" {
  description = "Stable browser-session JWT signing secret. Leave empty to generate one into Secret Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "image_tag" {
  description = "Initial Docker image tag for api/worker. Make deploy targets update Cloud Run images outside Terraform."
  type        = string
  default     = "latest"
}

variable "web_image_tag" {
  description = "Initial Docker image tag for the web SPA. Make deploy targets update Cloud Run images outside Terraform."
  type        = string
  default     = "latest"
}

# --- LB + IAP (always deployed; protects the app from scanners/bots) ---

variable "app_domain" {
  description = <<-EOT
    Public hostname your users hit (e.g. "tride.acme.com"). Leave empty
    to use the reserved load balancer IP through nip.io
    (tride-<lb-ip-with-dashes>.nip.io), which avoids custom DNS for dev.
    Cert is Google-managed.
  EOT
  type        = string
  default     = ""
}

variable "iap_oauth_client_id" {
  description = <<-EOT
    OAuth 2.0 client ID for IAP. The IAP OAuth Admin API was
    deprecated in July 2025, so this can no longer be safely managed
    from Terraform. This value is required; create it manually before
    applying the load balancer resources:

      1. GCP console → APIs & Services → OAuth consent screen.
         Create the screen (Internal type for Workspace orgs) and
         publish it.
      2. Same console → Credentials → Create Credentials → OAuth
         client ID → Application type "Web application".
      3. Add an Authorized redirect URI of
         https://iap.googleapis.com/v1/oauth/clientIds/<CLIENT_ID>:handleRedirect
         (you'll get the CLIENT_ID after creating the client; come
         back and add it).
      4. Copy the client ID + secret into the
         iap_oauth_client_id + iap_oauth_client_secret variables.
  EOT
  type        = string

  validation {
    condition     = trimspace(var.iap_oauth_client_id) != ""
    error_message = "iap_oauth_client_id is required. Create an IAP OAuth web client manually before applying Terraform."
  }
}

variable "iap_oauth_client_secret" {
  description = "OAuth 2.0 client secret matching iap_oauth_client_id. See iap_oauth_client_id for setup steps."
  type        = string
  sensitive   = true

  validation {
    condition     = trimspace(nonsensitive(var.iap_oauth_client_secret)) != ""
    error_message = "iap_oauth_client_secret is required. Create an IAP OAuth web client manually before applying Terraform."
  }
}

variable "iap_allowed_members" {
  description = <<-EOT
    Identities allowed to reach the app through IAP. Each entry is
    "user:alice@example.com", "group:eng@example.com", or
    "domain:example.com". Adding/removing team members =
    update this var + apply.
  EOT
  type        = list(string)

  validation {
    condition     = length(var.iap_allowed_members) > 0
    error_message = "iap_allowed_members must contain at least one user, group, or domain allowed through IAP."
  }
}

# --- Bootstrap admin ---

variable "alert_email" {
  description = "Gets an email when Tride gives up on a background job. Empty uses bootstrap_admin_email. Without both, no alert is created."
  type        = string
  default     = ""
}

variable "bootstrap_admin_email" {
  description = <<-EOT
    Email that may claim the first admin account by visiting the app
    while the users table is empty. Pinned at the API via
    BOOTSTRAP_ADMIN_EMAIL so IAP-admitted users at large can't race for
    it. Leave empty to let the first IAP visitor become admin (only
    safe with a narrow iap_allowed_members list).
  EOT
  type        = string
  default     = ""
}

# --- Google Drive connector ---

variable "connector_token_secret" {
  description = "Stable encryption/signing secret for connector OAuth state and stored connector credentials. Leave empty to generate one into Secret Manager."
  type        = string
  sensitive   = true
  default     = ""
}

variable "google_drive_client_id" {
  description = "OAuth web client ID used by the Google Drive connector. Leave empty to let an admin set it up in Tride."
  type        = string
  default     = ""
}

variable "google_drive_client_secret" {
  description = "OAuth web client secret used to exchange and refresh Google Drive tokens."
  type        = string
  sensitive   = true
  default     = ""
}

variable "google_drive_sync_interval_minutes" {
  description = "Minimum interval between automatic connected-source syncs."
  type        = number
  default     = 360
}

variable "connected_source_due_schedule" {
  description = "Cloud Scheduler cron for checking whether connected sources are due for sync."
  type        = string
  default     = "*/30 * * * *"
}

variable "cloud_scheduler_time_zone" {
  description = "Time zone used by Cloud Scheduler cron expressions."
  type        = string
  default     = "Etc/UTC"
}

# --- Private inference mode (opt-in) ---

variable "use_private_inference" {
  description = <<-EOT
    When true, deploys the inference (vLLM + Qwen2.5 72B AWQ on RTX Pro
    6000) and embed (bge-large) Cloud Run services and points
    api/worker at them via openai_compat. When false (default),
    api/worker use Vertex AI Gemini for both LLM and embeddings.

    SWITCHING MODES IS DESTRUCTIVE: EMBEDDING_DIM differs (768 ↔
    1024), and pgvector column type is fixed at first migrate. Flip
    only on a fresh DB or accept that ingested data will need re-ingest.
  EOT
  type        = bool
  default     = false
}

variable "inference_image_tag" {
  description = "Tag of the inference image (only used when use_private_inference=true)."
  type        = string
  default     = "latest"
}

variable "embed_image_tag" {
  description = "Tag of the embed image (only used when use_private_inference=true)."
  type        = string
  default     = "latest"
}

variable "inference_model_repo" {
  description = <<-EOT
    HuggingFace repo ID for the private-inference model. The first
    Cloud Build seeds weights from this repo into the models GCS
    bucket; subsequent builds detect existing weights and skip the
    seed step. Changing this var triggers a new download + upload on
    the next `make deploy-inference`.
  EOT
  type        = string
  default     = "Qwen/Qwen2.5-72B-Instruct-AWQ"
}

variable "inference_served_model_name" {
  description = "Name vLLM advertises through the OpenAI-compatible API. Clients pass this as the `model` field."
  type        = string
  default     = "qwen2.5-72b-instruct-awq"
}

variable "inference_max_model_len" {
  description = "Max context window length vLLM serves for the inference model."
  type        = number
  default     = 16384
}

variable "inference_quantization" {
  description = <<-EOT
    vLLM --quantization flag value. Default "awq_marlin" uses the
    Marlin kernel for AWQ-quantized weights — 2-4x faster decode than
    plain "awq" on Ampere/Hopper/Blackwell GPUs. Stick with "awq" only
    on older hardware where Marlin isn't supported, or override for a
    different quant scheme (gptq, gptq_marlin, fp8, etc.).
  EOT
  type        = string
  default     = "awq_marlin"
}

# --- Custom cloud model provider (OpenAI-compatible, opt-in) ---

variable "cloud_model_provider" {
  description = <<-EOT
    Model provider for cloud deployments when use_private_inference=false.
    "gemini" uses Vertex AI Gemini through service-account credentials.
    "openai_compat" points api/worker at the OpenAI-compatible values below
    and stores API keys in Secret Manager.

    use_private_inference=true takes precedence and wires the built-in private
    inference/embed Cloud Run services instead.
  EOT
  type        = string
  default     = "gemini"

  validation {
    condition     = contains(["gemini", "openai_compat"], var.cloud_model_provider)
    error_message = "cloud_model_provider must be either gemini or openai_compat."
  }
}

variable "cloud_gemini_llm_model" {
  description = "Gemini LLM model used by cloud Vertex AI deployments."
  type        = string
  default     = "gemini-4-hydrogen"
}

variable "cloud_gemini_llm_location" {
  description = <<-EOT
    Where Vertex AI runs the Gemini language model: "eu", "us" or "global".
    Empty picks it from region: europe-* uses "eu", us-* uses "us", and any
    other region uses "global", which can process requests in any country.
  EOT
  type        = string
  default     = ""
}

variable "cloud_decision_model" {
  description = <<-EOT
    Gemini model for quick decisions: how much research a chat message needs, whether
    sources support an answer, and which documents belong together. "off" skips all three.
    Warning: on Google Cloud this model is a preview. Google makes no data residency
    commitment for it yet, also not in the EU. Use "off" if you need one.
  EOT
  type        = string
  default     = "gemini-decision-2"
}

variable "document_connections" {
  description = "Find what the sections of documents say about each other. It uses extra model requests."
  type        = bool
  default     = true
}

variable "cloud_gemini_embed_model" {
  description = "Gemini embedding model used by cloud Vertex AI deployments."
  type        = string
  default     = "gemini-embedding-001"
}

variable "cloud_openai_base_url" {
  description = "Shared OpenAI-compatible base URL for cloud custom model deployments."
  type        = string
  default     = "https://api.openai.com/v1"
}

variable "cloud_openai_api_key" {
  description = "Shared API key for cloud OpenAI-compatible deployments. Stored in Secret Manager when set."
  type        = string
  sensitive   = true
  default     = ""
}

variable "cloud_openai_llm_model" {
  description = "Chat/completions model for cloud OpenAI-compatible deployments."
  type        = string
  default     = "gpt-4o-mini"
}

variable "cloud_openai_embed_model" {
  description = "Embedding model for cloud OpenAI-compatible deployments."
  type        = string
  default     = "text-embedding-3-small"
}

variable "cloud_openai_embedding_dim" {
  description = "Embedding dimension for the cloud OpenAI-compatible embedding model. Must be set before first migration."
  type        = number
  default     = 1536

  validation {
    condition     = var.cloud_openai_embedding_dim > 0
    error_message = "cloud_openai_embedding_dim must be greater than zero."
  }
}

variable "cloud_openai_llm_base_url" {
  description = "Optional per-role LLM base URL. Empty falls back to cloud_openai_base_url."
  type        = string
  default     = ""
}

variable "cloud_openai_llm_api_key" {
  description = "Optional per-role LLM API key. Empty falls back to cloud_openai_api_key."
  type        = string
  sensitive   = true
  default     = ""
}

variable "cloud_openai_embed_base_url" {
  description = "Optional per-role embedding base URL. Empty falls back to cloud_openai_base_url."
  type        = string
  default     = ""
}

variable "cloud_openai_embed_api_key" {
  description = "Optional per-role embedding API key. Empty falls back to cloud_openai_api_key."
  type        = string
  sensitive   = true
  default     = ""
}

variable "cloud_openai_llm_auth_mode" {
  description = "Auth mode for the cloud OpenAI-compatible LLM endpoint."
  type        = string
  default     = "static"

  validation {
    condition     = contains(["static", "oidc_gcp"], var.cloud_openai_llm_auth_mode)
    error_message = "cloud_openai_llm_auth_mode must be static or oidc_gcp."
  }
}

variable "cloud_openai_embed_auth_mode" {
  description = "Auth mode for the cloud OpenAI-compatible embedding endpoint."
  type        = string
  default     = "static"

  validation {
    condition     = contains(["static", "oidc_gcp"], var.cloud_openai_embed_auth_mode)
    error_message = "cloud_openai_embed_auth_mode must be static or oidc_gcp."
  }
}
