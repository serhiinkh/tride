resource "google_service_account" "api" {
  project      = var.project_id
  account_id   = "api-sa"
  display_name = "API service account"
}

resource "google_service_account" "worker" {
  project      = var.project_id
  account_id   = "worker-sa"
  display_name = "Worker service account"
}

# Identity used by the Pub/Sub push subscription to mint OIDC tokens
# targeted at the worker URL. Pub/Sub itself runs the push as this SA.
resource "google_service_account" "pubsub_pusher" {
  project      = var.project_id
  account_id   = "pubsub-pusher"
  display_name = "Pub/Sub push identity"
}

# Web (static SPA bundle behind LB+IAP). Just runs nginx; no GCP API
# calls so no extra grants needed.
resource "google_service_account" "web" {
  project      = var.project_id
  account_id   = "web-sa"
  display_name = "Web (SPA) service account"
}

# Inference + embed are private-mode opt-ins. Always create the SAs
# (cheap; no resources), but only grant invoker on the live services
# when var.use_private_inference is on (handled in env/main.tf).
resource "google_service_account" "inference" {
  project      = var.project_id
  account_id   = "inference-sa"
  display_name = "Private inference (vLLM) service account"
}

resource "google_service_account" "embed" {
  project      = var.project_id
  account_id   = "embed-sa"
  display_name = "Private embedding service account"
}

# Docling parse service — runs in a dedicated Cloud Run service to keep
# api + worker images slim. Only needs GCS read access.
resource "google_service_account" "parse" {
  project      = var.project_id
  account_id   = "parse-sa"
  display_name = "Parse (Docling) service account"
}
