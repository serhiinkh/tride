variable "project_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "env" {
  type    = string
  default = "dev"
}

# --- Default mode (Gemini) ---

variable "gemini_api_key" {
  description = <<-EOT
    Pasted into Secret Manager. Required for default (Gemini) mode;
    can be empty when use_private_inference=true (the secret is still
    created but unused). Empty on first apply is fine — set before
    deploying production traffic.
  EOT
  type        = string
  sensitive   = true
  default     = ""
}

variable "image_tag" {
  description = "Tag of the api/worker image in Artifact Registry. Defaults to a placeholder so the first apply can create infra before any image is built."
  type        = string
  default     = "bootstrap"
}

variable "web_image_tag" {
  description = "Tag of the web (SPA) image in Artifact Registry."
  type        = string
  default     = "bootstrap"
}

# --- LB + IAP (always deployed; protects the app from scanners/bots) ---

variable "app_domain" {
  description = <<-EOT
    Public hostname your users hit (e.g. "tride.acme.com"). Cert is
    Google-managed; you must point the domain's A record at the LB IP
    output after the first apply.
  EOT
  type        = string
}

variable "iap_oauth_client_id" {
  description = <<-EOT
    OAuth 2.0 client ID for IAP. The IAP OAuth Admin API was
    deprecated in July 2025, so this can no longer be safely managed
    from Terraform. One-time manual setup:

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
}

variable "iap_oauth_client_secret" {
  description = "OAuth 2.0 client secret matching iap_oauth_client_id. See iap_oauth_client_id for setup steps."
  type        = string
  sensitive   = true
}

variable "iap_allowed_members" {
  description = <<-EOT
    Identities allowed to reach the app through IAP. Each entry is
    "user:alice@example.com", "group:eng@example.com", or
    "domain:example.com". Adding/removing team members =
    update this var + apply.
  EOT
  type        = list(string)
  default     = []
}

# --- Private inference mode (opt-in) ---

variable "use_private_inference" {
  description = <<-EOT
    When true, deploys the inference (vLLM + llama3.3:70b on RTX Pro
    6000) and embed (bge-large) Cloud Run services and points
    api/worker at them via openai_compat. When false (default),
    api/worker use Gemini for both LLM and embeddings.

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
