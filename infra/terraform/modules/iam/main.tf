resource "google_service_account" "api" {
  project      = var.project_id
  account_id   = "rag-api-sa"
  display_name = "RAG API service account"
}

resource "google_service_account" "worker" {
  project      = var.project_id
  account_id   = "rag-worker-sa"
  display_name = "RAG worker service account"
}

# Identity used by the Pub/Sub push subscription to mint OIDC tokens
# targeted at the worker URL. Pub/Sub itself runs the push as this SA.
resource "google_service_account" "pubsub_pusher" {
  project      = var.project_id
  account_id   = "rag-pubsub-pusher"
  display_name = "RAG Pub/Sub push identity"
}
