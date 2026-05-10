# Tride dev environment.
#
# Two deployment modes from the same stack, chosen by var.use_private_inference:
#
# - false (default): Gemini-based. api + worker + web (behind LB+IAP).
#   Cheap, fast. Cost: ~$50-150/mo idle for an internal team.
#
# - true: adds inference (RTX Pro 6000, llama3.3:70b) and embed
#   (CPU, bge-large) Cloud Run services. api/worker env switches to
#   openai_compat pointing at internal URLs via OIDC. For privacy-
#   sensitive deployments. Cost: ~$200-400/mo idle plus inference time.
#
# Network protection layers (in order of how requests are blocked):
#  1. IAP at the LB — only Google identities in iap_allowed_members
#     reach Cloud Run at all. Stops 99% of scanner cost.
#  2. Internal ingress on worker / inference / embed — only callers
#     inside the project's network can hit them.
#  3. IAM roles/run.invoker on inference + embed — only api-sa and
#     worker-sa can authenticate.
#  4. App-layer cookie auth + project membership.

locals {
  api_name       = "api"
  worker_name    = "worker"
  web_name       = "web"
  inference_name = "inference"
  embed_name     = "embed"

  # Predict Cloud Run URLs from the naming convention so a single
  # `terraform apply` can wire Pub/Sub OIDC + service-to-service env
  # vars without a two-pass dance. This pattern is already used for
  # the worker; reused here for inference + embed when private mode
  # is on.
  predicted_worker_url    = "https://${local.worker_name}-${data.google_project.this.number}.${var.region}.run.app"
  predicted_inference_url = "https://${local.inference_name}-${data.google_project.this.number}.${var.region}.run.app"
  predicted_embed_url     = "https://${local.embed_name}-${data.google_project.this.number}.${var.region}.run.app"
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
    "compute.googleapis.com", # LB
    "iap.googleapis.com",     # IAP
  ])
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# --- Shared platform pieces (always deployed regardless of mode) ---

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
    module.iam.web_sa_email,
    module.iam.inference_sa_email,
    module.iam.embed_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "files_bucket" {
  source     = "../../modules/gcs-bucket"
  project_id = var.project_id
  name       = "${var.project_id}-${var.env}-files"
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

# Gemini secret is created in both modes. In default mode it's used
# by api/worker; in private mode it's just unused (cheap; ~$0.06/mo
# per active version).
module "secret_gemini" {
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  secret_id    = "gemini-api-key"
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

resource "google_cloud_run_v2_service_iam_member" "worker_invoker" {
  project  = var.project_id
  location = var.region
  name     = local.worker_name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${module.iam.pubsub_pusher_sa_email}"

  depends_on = [module.worker]
}

# --- Env composition: model-mode flips the LLM/embed env block ---

locals {
  model_env = var.use_private_inference ? {
    LLM_PROVIDER           = "openai_compat"
    EMBEDDING_PROVIDER     = "openai_compat"
    OPENAI_LLM_BASE_URL    = "${local.predicted_inference_url}/v1"
    OPENAI_EMBED_BASE_URL  = "${local.predicted_embed_url}/v1"
    OPENAI_LLM_MODEL       = "llama-3.3-70b-instruct"
    OPENAI_EMBED_MODEL     = "bge-large"
    OPENAI_LLM_AUTH_MODE   = "oidc_gcp"
    OPENAI_EMBED_AUTH_MODE = "oidc_gcp"
    EMBEDDING_DIM          = "1024"
    } : {
    LLM_PROVIDER       = "gemini"
    EMBEDDING_PROVIDER = "gemini"
    GEMINI_LLM_MODEL   = "gemini-2.5-flash"
    GEMINI_EMBED_MODEL = "gemini-embedding-001"
    EMBEDDING_DIM      = "768"
    # GEMINI_API_KEY arrives via shared_secret_env (Secret Manager)
  }

  shared_env = merge(local.model_env, {
    MAX_FILE_BYTES  = "52428800"
    STORAGE_BACKEND = "gcs"
    QUEUE_BACKEND   = "pubsub"
    SECRETS_BACKEND = "gcp"
    GCS_BUCKET      = module.files_bucket.name
    PUBSUB_PROJECT  = var.project_id
    PUBSUB_TOPIC    = module.pubsub.topic_name
    GCP_PROJECT_ID  = var.project_id
    WEB_BASE_URL    = "https://${var.app_domain}"
    DATABASE_URL    = "postgresql+psycopg://${module.cloud_sql.user}:__from_secret__@/${module.cloud_sql.database_name}?host=/cloudsql/${module.cloud_sql.connection_name}"
  })

  # Gemini API key is only meaningful in default mode. Mounting it in
  # private mode is harmless (the code only reads it when LLM_PROVIDER
  # == "gemini") but pointless; we conditionally include.
  shared_secret_env = var.use_private_inference ? {} : {
    GEMINI_API_KEY = {
      secret_id = module.secret_gemini.secret_id
      version   = "latest"
    }
  }

  api_image       = "${module.artifact_registry.image_prefix}/api:${var.image_tag}"
  worker_image    = "${module.artifact_registry.image_prefix}/worker:${var.image_tag}"
  web_image       = "${module.artifact_registry.image_prefix}/web:${var.web_image_tag}"
  inference_image = "${module.artifact_registry.image_prefix}/inference:${var.inference_image_tag}"
  embed_image     = "${module.artifact_registry.image_prefix}/embed:${var.embed_image_tag}"
}

# --- Cloud Run services ---

# api: behind the LB+IAP, no public ingress. The LB is the only
# external entry point.
module "api" {
  source                   = "../../modules/cloud-run-service"
  project_id               = var.project_id
  region                   = var.region
  name                     = local.api_name
  image                    = local.api_image
  service_account_email    = module.iam.api_sa_email
  ingress                  = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  allow_unauthenticated    = false # IAP gates this at the LB; service itself stays IAM-protected
  cpu                      = "1"
  memory                   = "512Mi"
  concurrency              = 40
  max_instances            = 4
  cloudsql_connection_name = module.cloud_sql.connection_name

  env = merge(local.shared_env, {
    WORKER_MODE          = "false"
    PUBSUB_OIDC_AUDIENCE = local.predicted_worker_url
  })
  secret_env = local.shared_secret_env

  depends_on = [
    module.cloud_sql,
    module.secret_gemini,
    module.secret_db_password,
  ]
}

# worker: 2 vCPU / 4 GiB minimum for Docling. CPU always-allocated so
# parses don't get throttled mid-flight. Concurrency=1 to avoid OOM
# when two big PDFs land at once. Internal-only ingress; Pub/Sub push
# uses an OIDC token validated by Cloud Run.
module "worker" {
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.worker_name
  image                 = local.worker_image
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

# web: tiny nginx serving the SPA bundle. Behind the same LB+IAP.
module "web" {
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.web_name
  image                 = local.web_image
  service_account_email = module.iam.web_sa_email
  ingress               = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  allow_unauthenticated = false # IAP at the LB
  cpu                   = "1"
  memory                = "256Mi"
  concurrency           = 80
  max_instances         = 2
}

# inference: GPU-backed vLLM serving llama3.3:70b. ONLY deployed in
# private mode; otherwise api/worker talk to Gemini and we save the
# RTX Pro 6000 idle cost (small, but not zero — request-based billing
# still has a base instance fee).
module "inference" {
  count                 = var.use_private_inference ? 1 : 0
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region # Must be us-central1 for RTX Pro 6000
  name                  = local.inference_name
  image                 = local.inference_image
  service_account_email = module.iam.inference_sa_email
  ingress               = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  allow_unauthenticated = false
  cpu                   = "32"
  memory                = "96Gi"
  gpu_type              = "nvidia-rtx-pro-6000"
  concurrency           = 4
  max_instances         = 2
  timeout_seconds       = 600
  cpu_always_allocated  = false # request-based billing
}

# embed: CPU-only Ollama serving bge-large. ONLY in private mode.
module "embed" {
  count                 = var.use_private_inference ? 1 : 0
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.embed_name
  image                 = local.embed_image
  service_account_email = module.iam.embed_sa_email
  ingress               = "INGRESS_TRAFFIC_INTERNAL_ONLY"
  allow_unauthenticated = false
  cpu                   = "2"
  memory                = "4Gi"
  concurrency           = 20
  max_instances         = 3
  cpu_always_allocated  = false
}

# Cross-service IAM: api + worker can invoke inference + embed.
# Conditional on private mode (services don't exist otherwise).
resource "google_cloud_run_v2_service_iam_member" "api_invokes_inference" {
  count      = var.use_private_inference ? 1 : 0
  project    = var.project_id
  location   = var.region
  name       = local.inference_name
  role       = "roles/run.invoker"
  member     = "serviceAccount:${module.iam.api_sa_email}"
  depends_on = [module.inference]
}

resource "google_cloud_run_v2_service_iam_member" "worker_invokes_inference" {
  count      = var.use_private_inference ? 1 : 0
  project    = var.project_id
  location   = var.region
  name       = local.inference_name
  role       = "roles/run.invoker"
  member     = "serviceAccount:${module.iam.worker_sa_email}"
  depends_on = [module.inference]
}

resource "google_cloud_run_v2_service_iam_member" "api_invokes_embed" {
  count      = var.use_private_inference ? 1 : 0
  project    = var.project_id
  location   = var.region
  name       = local.embed_name
  role       = "roles/run.invoker"
  member     = "serviceAccount:${module.iam.api_sa_email}"
  depends_on = [module.embed]
}

resource "google_cloud_run_v2_service_iam_member" "worker_invokes_embed" {
  count      = var.use_private_inference ? 1 : 0
  project    = var.project_id
  location   = var.region
  name       = local.embed_name
  role       = "roles/run.invoker"
  member     = "serviceAccount:${module.iam.worker_sa_email}"
  depends_on = [module.embed]
}

# --- External HTTPS LB + IAP (always; protects api + web) ---

resource "google_compute_global_address" "lb_ip" {
  project = var.project_id
  name    = "tride-lb-ip"
}

resource "google_compute_managed_ssl_certificate" "cert" {
  project = var.project_id
  name    = "tride-cert"
  managed {
    domains = [var.app_domain]
  }
}

resource "google_compute_region_network_endpoint_group" "api_neg" {
  project               = var.project_id
  name                  = "api-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = local.api_name
  }
  depends_on = [module.api]
}

resource "google_compute_region_network_endpoint_group" "web_neg" {
  project               = var.project_id
  name                  = "web-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = local.web_name
  }
  depends_on = [module.web]
}

# OAuth client for IAP is managed manually in the GCP console (the
# IAP OAuth Admin API is deprecated since July 2025). Pass the
# credentials in via vars; see variables.tf for the setup runbook.
resource "google_compute_backend_service" "api_backend" {
  project               = var.project_id
  name                  = "api-backend"
  protocol              = "HTTP"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  timeout_sec           = 60
  backend {
    group = google_compute_region_network_endpoint_group.api_neg.id
  }
  iap {
    enabled              = true
    oauth2_client_id     = var.iap_oauth_client_id
    oauth2_client_secret = var.iap_oauth_client_secret
  }
}

resource "google_compute_backend_service" "web_backend" {
  project               = var.project_id
  name                  = "web-backend"
  protocol              = "HTTP"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  timeout_sec           = 30
  backend {
    group = google_compute_region_network_endpoint_group.web_neg.id
  }
  iap {
    enabled              = true
    oauth2_client_id     = var.iap_oauth_client_id
    oauth2_client_secret = var.iap_oauth_client_secret
  }
}

resource "google_compute_url_map" "lb" {
  project         = var.project_id
  name            = "tride-lb"
  default_service = google_compute_backend_service.web_backend.id

  host_rule {
    hosts        = [var.app_domain]
    path_matcher = "main"
  }

  path_matcher {
    name            = "main"
    default_service = google_compute_backend_service.web_backend.id

    # API paths go to api; everything else falls through to the SPA.
    path_rule {
      paths   = ["/v1/*", "/healthz"]
      service = google_compute_backend_service.api_backend.id
    }
  }
}

resource "google_compute_target_https_proxy" "lb" {
  project          = var.project_id
  name             = "tride-https-proxy"
  url_map          = google_compute_url_map.lb.id
  ssl_certificates = [google_compute_managed_ssl_certificate.cert.id]
}

resource "google_compute_global_forwarding_rule" "lb" {
  project               = var.project_id
  name                  = "tride-forwarding-rule"
  target                = google_compute_target_https_proxy.lb.id
  port_range            = "443"
  ip_address            = google_compute_global_address.lb_ip.address
  load_balancing_scheme = "EXTERNAL_MANAGED"
}

# Per-member IAP grants. Adding/removing team members = update the
# var + apply.
resource "google_iap_web_backend_service_iam_member" "api_users" {
  for_each            = toset(var.iap_allowed_members)
  project             = var.project_id
  web_backend_service = google_compute_backend_service.api_backend.name
  role                = "roles/iap.httpsResourceAccessor"
  member              = each.value
}

resource "google_iap_web_backend_service_iam_member" "web_users" {
  for_each            = toset(var.iap_allowed_members)
  project             = var.project_id
  web_backend_service = google_compute_backend_service.web_backend.name
  role                = "roles/iap.httpsResourceAccessor"
  member              = each.value
}
