variable "project_id" {
  type = string
}

variable "paused" {
  description = "When true, stops Cloud SQL (data preserved, storage still billed). Saves ~$10-15/mo. Toggle with: terraform apply -var paused=true"
  type        = bool
  default     = false
}

variable "parse_image_tag" {
  description = "Initial Docker image tag for the parse service. Make deploy targets update Cloud Run images outside Terraform."
  type        = string
  default     = "latest"
}

variable "region" {
  type    = string
  default = "us-central1"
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
  description = "OAuth web client ID used by the Google Drive connector and Picker. Leave empty to disable the connector UI at runtime."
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
    When true, deploys the inference (vLLM + llama3.3:70b on RTX Pro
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
