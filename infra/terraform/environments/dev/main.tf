locals {
  api_name    = "rag-api"
  worker_name = "rag-worker"

  # Two-pass apply: on the first pass these URLs don't exist yet because
  # the Cloud Run services haven't been created. Predict them from the
  # naming convention so Pub/Sub + OIDC audience can be wired in one go.
  predicted_worker_url = "https://${local.worker_name}-${data.google_project.this.number}.${var.region}.run.app"
}

data "google_project" "this" {
  project_id = var.project_id
}

resource "google_project_service" "apis" {
  for_each = toset([
    "run.googleapis.com",
    "sqladmin.googleapis.com",
    "secretmanager.googleapis.com",
    "pubsub.googleapis.com",
    "storage.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
  ])
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

module "iam" {
  source     = "../../modules/iam"
  project_id = var.project_id

  depends_on = [google_project_service.apis]
}

module "artifact_registry" {
  source     = "../../modules/artifact-registry"
  project_id = var.project_id
  region     = var.region
  reader_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "files_bucket" {
  source     = "../../modules/gcs-bucket"
  project_id = var.project_id
  name       = "${var.project_id}-${var.env}-rag-files"
  location   = var.region
  writer_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]
  force_destroy = true # dev only

  depends_on = [google_project_service.apis]
}

module "cloud_sql" {
  source     = "../../modules/cloud-sql-postgres"
  project_id = var.project_id
  region     = var.region

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "api_sql_client" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = "serviceAccount:${module.iam.api_sa_email}"
}

resource "google_project_iam_member" "worker_sql_client" {
  project = var.project_id
  role    = "roles/cloudsql.client"
  member  = "serviceAccount:${module.iam.worker_sa_email}"
}

module "secret_gemini" {
  source     = "../../modules/secret-manager"
  project_id = var.project_id
  secret_id  = "gemini-api-key"
  # Empty placeholder on first apply; rotate via gcloud or another apply
  # after pasting the real key into terraform.tfvars.
  secret_value = var.gemini_api_key
  accessor_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "secret_db_password" {
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  secret_id    = "db-password"
  secret_value = module.cloud_sql.password
  accessor_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

# Pub/Sub topic + push subscription targeting the worker. The push URL
# is predicted from the Cloud Run naming convention so a single
# `terraform apply` can wire everything up; a second apply after image
# push will reconcile any drift.
module "pubsub" {
  source             = "../../modules/pubsub"
  project_id         = var.project_id
  push_endpoint      = "${local.predicted_worker_url}/_internal/jobs"
  push_oidc_audience = local.predicted_worker_url
  pusher_sa_email    = module.iam.pubsub_pusher_sa_email
  publisher_sa_emails = [
    module.iam.api_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

# The pusher SA must be allowed to invoke the worker.
resource "google_cloud_run_v2_service_iam_member" "worker_invoker" {
  project  = var.project_id
  location = var.region
  name     = local.worker_name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${module.iam.pubsub_pusher_sa_email}"

  depends_on = [module.worker]
}

locals {
  shared_env = {
    EMBEDDING_DIM      = "768"
    MAX_FILE_BYTES     = "52428800"
    EMBEDDING_PROVIDER = "gemini"
    LLM_PROVIDER       = "gemini"
    STORAGE_BACKEND    = "gcs"
    QUEUE_BACKEND      = "pubsub"
    SECRETS_BACKEND    = "gcp"
    AUTH_BACKEND       = "api_key"
    GCS_BUCKET         = module.files_bucket.name
    PUBSUB_PROJECT     = var.project_id
    PUBSUB_TOPIC       = module.pubsub.topic_name
    GCP_PROJECT_ID     = var.project_id
    # Postgres reachable via the Cloud SQL proxy unix socket mounted at /cloudsql.
    DATABASE_URL = "postgresql+psycopg://${module.cloud_sql.user}:__from_secret__@/${module.cloud_sql.database_name}?host=/cloudsql/${module.cloud_sql.connection_name}"
  }

  shared_secret_env = {
    GEMINI_API_KEY = {
      secret_id = module.secret_gemini.secret_id
      version   = "latest"
    }
  }

  image = "${module.artifact_registry.image_prefix}/rag:${var.image_tag}"
}

module "api" {
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.api_name
  image                 = local.image
  service_account_email = module.iam.api_sa_email
  allow_unauthenticated = true
  cpu                   = "1"
  memory                = "512Mi"
  concurrency           = 40
  max_instances         = 4
  cloudsql_connection_name = module.cloud_sql.connection_name

  env = merge(local.shared_env, {
    WORKER_MODE              = "false"
    PUBSUB_OIDC_AUDIENCE     = local.predicted_worker_url
  })
  secret_env = local.shared_secret_env

  depends_on = [
    module.cloud_sql,
    module.secret_gemini,
    module.secret_db_password,
  ]
}

# Worker: 2 vCPU / 4 GiB minimum for Docling. CPU always-allocated so
# parses don't get throttled mid-flight. Concurrency=1 to avoid OOM
# when two big PDFs land at once. Internal-only ingress; Pub/Sub push
# uses an OIDC token validated by Cloud Run.
module "worker" {
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.worker_name
  image                 = local.image
  service_account_email = module.iam.worker_sa_email
  allow_unauthenticated = false
  ingress               = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  cpu                   = "2"
  memory                = "4Gi"
  concurrency           = 1
  max_instances         = 5
  cpu_always_allocated  = true
  timeout_seconds       = 600

  env = merge(local.shared_env, {
    WORKER_MODE = "true"
  })
  secret_env = local.shared_secret_env

  depends_on = [
    module.cloud_sql,
    module.secret_gemini,
    module.secret_db_password,
  ]
}
