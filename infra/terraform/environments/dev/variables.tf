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

variable "iap_oauth_client_secret_version" {
  description = "Version of the secret iap-oauth-client-secret in Secret Manager. `make gcp` saves the secret and sets this."
  type        = string

  validation {
    condition     = can(regex("^[1-9][0-9]*$", var.iap_oauth_client_secret_version))
    error_message = "The client secret is not in Secret Manager yet. Run `make gcp`, which saves it there."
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

variable "google_drive_client_id" {
  description = "OAuth web client ID used by the Google Drive connector. Leave empty to let an admin set it up in Tride."
  type        = string
  default     = ""
}

variable "google_drive_client_secret_version" {
  description = "Version of the secret google-drive-client-secret in Secret Manager, the Google Drive client secret. Set by `make gcp`."
  type        = string
  default     = ""
}

variable "google_drive_sync_interval_minutes" {
  description = "Minutes between the end of a sync and the next one. Changes in Google Drive start a sync sooner, so this one only finds what they missed."
  type        = number
  default     = 50
}

variable "connected_source_due_schedule" {
  description = "Cloud Scheduler cron for checking whether connected sources changed or are due for sync."
  type        = string
  default     = "*/5 * * * *"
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
    api/worker at them. When false (default), api/worker use
    base_model, embedding_model and decision_model.

    SWITCHING MODES IS DESTRUCTIVE: the vector size differs (768 ↔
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

# --- Models ---

variable "base_model" {
  description = "Writes the answers and summaries. Model Providers in the docs lists the tested models."
  type        = string
  default     = "gemini-4-hydrogen"
}

variable "embedding_model" {
  description = "Makes documents searchable. Do not change it after the first documents."
  type        = string
  default     = "gemini-embedding-001"
}

variable "decision_model" {
  description = <<-EOT
    Makes quick decisions: how much research a chat message needs, whether sources support
    an answer, and which documents belong together. Empty uses the one from the provider of
    base_model. "off" skips all three.
    Warning: on Google Cloud the Gemini one is a preview. Google makes no data residency
    commitment for it yet, also not in the EU. Use "off" if you need one.
  EOT
  type        = string
  default     = ""
}

variable "openai_api_key_version" {
  description = "Version of the secret openai-api-key in Secret Manager. Set by `make gcp`."
  type        = string
  default     = ""
}

variable "custom_base_url" {
  description = "Address of your own OpenAI-compatible model server, for models named custom/MODEL."
  type        = string
  default     = ""
}

variable "custom_api_key_version" {
  description = "Version of the secret custom-api-key in Secret Manager. Set by `make gcp`."
  type        = string
  default     = ""
}

variable "custom_embedding_base_url" {
  description = "Address of the embedding model, if it differs from custom_base_url."
  type        = string
  default     = ""
}

variable "custom_embedding_api_key_version" {
  description = "Version of the secret custom-embedding-api-key in Secret Manager. Empty uses the one of custom_base_url. Set by `make gcp`."
  type        = string
  default     = ""
}

variable "custom_google_auth" {
  description = "Sign in to your own model server as the service account, for private Cloud Run services."
  type        = bool
  default     = false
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

variable "document_connections" {
  description = "Find what the sections of documents say about each other. It uses extra model requests."
  type        = bool
  default     = true
}
