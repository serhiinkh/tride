# Tride dev environment.
#
# Cloud model paths:
#
# - Default: Vertex AI Gemini. Cheap, fast, no API key in cloud.
# - Custom OpenAI-compatible: api/worker use external or self-hosted
#   OpenAI-compatible endpoints configured by terraform.tfvars.
# - Private inference: adds inference (RTX Pro 6000, Qwen2.5 72B AWQ) and
#   embed (CPU, bge-large) Cloud Run services. This takes precedence over
#   cloud_model_provider and wires api/worker to internal URLs via OIDC.
#
# Network protection layers (in order of how requests are blocked):
#  0. Cloud Armor at the LB limits sign-in attempts per IP address.
#  1. IAP at the LB — only Google identities in iap_allowed_members
#     reach the web app and the API. Agents cannot pass IAP, so the
#     agents service is public. It has only MCP and the OAuth routes that
#     agents call themselves, and every MCP request needs a Tride token.
#     People approve an agent in the browser, behind IAP.
#  2. Internal ingress on worker / inference / embed — only callers
#     inside the project's network can hit them.
#  3. IAM roles/run.invoker on inference + embed — only api-sa and
#     worker-sa can authenticate.
#  4. App-layer cookie auth + project membership.

locals {
  api_name       = "api"
  worker_name    = "worker"
  web_name       = "web"
  agents_name    = "agents"
  inference_name = "inference"
  embed_name     = "embed"
  parse_name     = "parse"

  # Predict Cloud Run URLs from the naming convention so a single
  # `terraform apply` can wire Pub/Sub OIDC + service-to-service env
  # vars without a two-pass dance. This pattern is already used for
  # the worker; reused here for inference + embed when private mode
  # is on.
  predicted_worker_url    = "https://${local.worker_name}-${data.google_project.this.number}.${var.region}.run.app"
  predicted_inference_url = "https://${local.inference_name}-${data.google_project.this.number}.${var.region}.run.app"
  predicted_embed_url     = "https://${local.embed_name}-${data.google_project.this.number}.${var.region}.run.app"
  nip_io_domain           = "tride-${replace(google_compute_global_address.lb_ip.address, ".", "-")}.nip.io"
  # Only in Europe, because a change replaces the secrets of an existing deployment.
  secret_location      = startswith(var.region, "europe-") ? var.region : ""
  effective_app_domain = var.app_domain != "" ? var.app_domain : local.nip_io_domain

  # GCS prefix the inference container reads weights from. Derived from
  # the HF repo so var.inference_model_repo is the single source of truth
  # for "which model do we serve"; matches the derivation in
  # apps/inference/cloudbuild.yaml's seed step.
  inference_model_gcs_prefix = lower(replace(var.inference_model_repo, "/", "_"))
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
    "cloudscheduler.googleapis.com",
    "servicenetworking.googleapis.com",
    "aiplatform.googleapis.com", # Vertex AI Gemini via service accounts
    "iam.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com", # Email when a background job is given up
    "iamcredentials.googleapis.com",
    "compute.googleapis.com", # LB
    "iap.googleapis.com",     # IAP
    "drive.googleapis.com",   # Google Drive connector
  ])
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

# --- Private network for Cloud Run -> Cloud SQL ---

resource "google_compute_network" "private" {
  project                 = var.project_id
  name                    = "tride-private"
  auto_create_subnetworks = false

  depends_on = [google_project_service.apis]
}

resource "google_compute_subnetwork" "serverless" {
  project                  = var.project_id
  region                   = var.region
  name                     = "tride-serverless"
  network                  = google_compute_network.private.id
  ip_cidr_range            = "10.10.0.0/24"
  private_ip_google_access = true
}

resource "google_compute_global_address" "private_service_range" {
  project       = var.project_id
  name          = "tride-private-service-range"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 16
  network       = google_compute_network.private.id
}

resource "google_service_networking_connection" "private_vpc_connection" {
  network                 = google_compute_network.private.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.private_service_range.name]

  depends_on = [google_project_service.apis]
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
    module.iam.parse_sa_email,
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
  reader_sa_emails = [
    module.iam.parse_sa_email,
  ]
  force_destroy = !var.deletion_protection

  depends_on = [google_project_service.apis]
}

# Model weights for the private-mode inference service. The bucket is
# only created when private inference is enabled. The first
# `make deploy-inference` after this bucket is created seeds it from
# HuggingFace via the cloudbuild.yaml seed step; subsequent builds
# skip the seed when objects are already present. The inference
# container reads from this bucket at startup over Direct VPC + Private
# Google Access (no public-internet egress).
module "models_bucket" {
  count      = var.use_private_inference ? 1 : 0
  source     = "../../modules/gcs-bucket"
  project_id = var.project_id
  name       = "${var.project_id}-${var.env}-models"
  location   = var.region
  # Both legacy ("<num>@cloudbuild.gserviceaccount.com") and current
  # ("<num>-compute@developer.gserviceaccount.com") Cloud Build SAs are
  # granted writer so the cloudbuild.yaml seed step can upload weights
  # regardless of which default the project is using.
  writer_sa_emails = [
    "${data.google_project.this.number}@cloudbuild.gserviceaccount.com",
    "${data.google_project.this.number}-compute@developer.gserviceaccount.com",
  ]
  reader_sa_emails = [
    module.iam.inference_sa_email,
  ]
  force_destroy = true # dev only

  depends_on = [google_project_service.apis]
}

module "cloud_sql" {
  source              = "../../modules/cloud-sql-postgres"
  project_id          = var.project_id
  region              = var.region
  private_network     = google_compute_network.private.id
  activation_policy   = var.paused ? "NEVER" : "ALWAYS"
  tier                = var.database_tier
  availability_type   = var.database_high_availability ? "REGIONAL" : "ZONAL"
  deletion_protection = var.deletion_protection
  # Default Gemini-mode database. The pgvector column width is fixed at
  # first migrate, so we keep one DB per embedding dimension instead of
  # dropping/recreating the schema each time someone toggles the model
  # provider.
  database_name = "tride_gemini"
  iam_service_account_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [
    google_project_service.apis,
    google_service_networking_connection.private_vpc_connection,
  ]
}

# Companion database for private-inference mode (1024-dim bge-large
# embeddings). Lives in the same Cloud SQL instance as tride_gemini —
# negligible extra cost, but keeps the two providers' data fully
# isolated so flipping use_private_inference doesn't require a schema
# reset. Whichever DB the active provider isn't using stays untouched.
resource "google_sql_database" "tride_private" {
  project  = var.project_id
  instance = module.cloud_sql.instance_name
  name     = "tride_private"
}

locals {
  # DB the api/worker/migrate job connect to, based on the active
  # provider. Each DB owns its own pgvector schema at the right width:
  # tride_gemini = vector(768) (Vertex AI / OpenAI text-embedding-3-small
  # at 768-dim setting), tride_private = vector(1024) (bge-large).
  # First time a DB is selected after creation, run the migrate Cloud
  # Run job once to populate the schema; existing data in the inactive
  # DB is preserved across switches.
  active_database_name = var.use_private_inference ? google_sql_database.tride_private.name : module.cloud_sql.database_name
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

resource "google_project_iam_member" "api_sql_instance_user" {
  project = var.project_id
  role    = "roles/cloudsql.instanceUser"
  member  = "serviceAccount:${module.iam.api_sa_email}"
}

resource "google_project_iam_member" "worker_sql_instance_user" {
  project = var.project_id
  role    = "roles/cloudsql.instanceUser"
  member  = "serviceAccount:${module.iam.worker_sa_email}"
}

resource "google_project_iam_member" "api_vertex_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${module.iam.api_sa_email}"
}

resource "google_project_iam_member" "worker_vertex_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${module.iam.worker_sa_email}"
}

resource "random_password" "jwt_secret" {
  length  = 48
  special = false
}

resource "random_password" "connector_token_secret" {
  length  = 48
  special = false
}

module "secret_jwt" {
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  location     = local.secret_location
  secret_id    = "jwt-secret"
  secret_value = var.jwt_secret != "" ? var.jwt_secret : random_password.jwt_secret.result
  accessor_sa_emails = [
    module.iam.api_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "secret_connector_token" {
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  location     = local.secret_location
  secret_id    = "connector-token-secret"
  secret_value = var.connector_token_secret != "" ? var.connector_token_secret : random_password.connector_token_secret.result
  accessor_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "secret_google_drive_client_secret" {
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  location     = local.secret_location
  secret_id    = "google-drive-client-secret"
  secret_value = var.google_drive_client_secret != "" ? var.google_drive_client_secret : "unused"
  accessor_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "secret_openai_api_key" {
  count        = !var.use_private_inference && var.cloud_model_provider == "openai_compat" && var.cloud_openai_api_key != "" ? 1 : 0
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  location     = local.secret_location
  secret_id    = "openai-api-key"
  secret_value = var.cloud_openai_api_key
  accessor_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "secret_openai_llm_api_key" {
  count        = !var.use_private_inference && var.cloud_model_provider == "openai_compat" && var.cloud_openai_llm_api_key != "" ? 1 : 0
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  location     = local.secret_location
  secret_id    = "openai-llm-api-key"
  secret_value = var.cloud_openai_llm_api_key
  accessor_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

module "secret_openai_embed_api_key" {
  count        = !var.use_private_inference && var.cloud_model_provider == "openai_compat" && var.cloud_openai_embed_api_key != "" ? 1 : 0
  source       = "../../modules/secret-manager"
  project_id   = var.project_id
  location     = local.secret_location
  secret_id    = "openai-embed-api-key"
  secret_value = var.cloud_openai_embed_api_key
  accessor_sa_emails = [
    module.iam.api_sa_email,
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

# Google keeps the logs of a project in a "global" location by default.
resource "google_logging_project_bucket_config" "regional" {
  project        = var.project_id
  location       = var.region
  bucket_id      = "tride-logs"
  retention_days = 30

  depends_on = [google_project_service.apis]
}

# Terraform takes over the existing _Default sink. The filter is Google's own.
# Administrator audit logs stay in the _Required bucket, which cannot be moved.
resource "google_logging_project_sink" "default" {
  project                = var.project_id
  name                   = "_Default"
  destination            = "logging.googleapis.com/${google_logging_project_bucket_config.regional.id}"
  unique_writer_identity = true
  filter                 = <<-EOT
    NOT LOG_ID("cloudaudit.googleapis.com/activity") AND NOT LOG_ID("externalaudit.googleapis.com/activity") AND NOT LOG_ID("cloudaudit.googleapis.com/system_event") AND NOT LOG_ID("externalaudit.googleapis.com/system_event") AND NOT LOG_ID("cloudaudit.googleapis.com/access_transparency") AND NOT LOG_ID("externalaudit.googleapis.com/access_transparency")
  EOT
}

module "pubsub" {
  source             = "../../modules/pubsub"
  project_id         = var.project_id
  storage_regions    = [var.region]
  push_endpoint      = "${local.predicted_worker_url}/_internal/jobs"
  push_oidc_audience = local.predicted_worker_url
  pusher_sa_email    = module.iam.pubsub_pusher_sa_email
  publisher_sa_emails = [
    module.iam.api_sa_email,
    # Worker re-publishes after stage-1 (parse+chunk) to enqueue stage-2
    # (embed_batch_job) messages, so it needs publisher rights too.
    module.iam.worker_sa_email,
  ]

  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic_iam_member" "cloud_scheduler_publisher" {
  project = var.project_id
  topic   = module.pubsub.topic_name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:service-${data.google_project.this.number}@gcp-sa-cloudscheduler.iam.gserviceaccount.com"

  depends_on = [google_project_service.apis]
}

resource "google_cloud_scheduler_job" "connected_sources_due" {
  project     = var.project_id
  region      = var.region
  name        = "connected-sources-due"
  description = "Periodically checks connected sources and queues due sync jobs."
  schedule    = var.connected_source_due_schedule
  time_zone   = var.cloud_scheduler_time_zone

  pubsub_target {
    topic_name = "projects/${var.project_id}/topics/${module.pubsub.topic_name}"
    data       = base64encode(jsonencode({ task = "connected_sources_due_job", payload = {} }))
  }

  depends_on = [
    google_project_service.apis,
    google_pubsub_topic_iam_member.cloud_scheduler_publisher,
  ]
}

resource "google_project_service_identity" "iap" {
  provider = google-beta
  project  = var.project_id
  service  = "iap.googleapis.com"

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

resource "google_cloud_run_v2_service_iam_member" "iap_api_invoker" {
  project  = var.project_id
  location = var.region
  name     = local.api_name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_project_service_identity.iap.email}"

  depends_on = [module.api]
}

resource "google_cloud_run_v2_service_iam_member" "iap_web_invoker" {
  project  = var.project_id
  location = var.region
  name     = local.web_name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_project_service_identity.iap.email}"

  depends_on = [module.web]
}

# --- Env composition: model-mode flips the LLM/embed env block ---

locals {
  custom_openai_env = merge(
    {
      LLM_PROVIDER           = "openai_compat"
      EMBEDDING_PROVIDER     = "openai_compat"
      EMBEDDING_DIM          = tostring(var.cloud_openai_embedding_dim)
      OPENAI_BASE_URL        = var.cloud_openai_base_url
      OPENAI_LLM_MODEL       = var.cloud_openai_llm_model
      OPENAI_EMBED_MODEL     = var.cloud_openai_embed_model
      OPENAI_LLM_AUTH_MODE   = var.cloud_openai_llm_auth_mode
      OPENAI_EMBED_AUTH_MODE = var.cloud_openai_embed_auth_mode
    },
    var.cloud_openai_llm_base_url != "" ? { OPENAI_LLM_BASE_URL = var.cloud_openai_llm_base_url } : {},
    var.cloud_openai_embed_base_url != "" ? { OPENAI_EMBED_BASE_URL = var.cloud_openai_embed_base_url } : {}
  )

  model_env = var.use_private_inference ? {
    LLM_PROVIDER           = "openai_compat"
    EMBEDDING_PROVIDER     = "openai_compat"
    OPENAI_LLM_BASE_URL    = "${local.predicted_inference_url}/v1"
    OPENAI_EMBED_BASE_URL  = "${local.predicted_embed_url}/v1"
    OPENAI_LLM_MODEL       = "qwen2.5-72b-instruct-awq"
    OPENAI_EMBED_MODEL     = "bge-large"
    OPENAI_LLM_AUTH_MODE   = "oidc_gcp"
    OPENAI_EMBED_AUTH_MODE = "oidc_gcp"
    EMBEDDING_DIM          = "1024"
    } : var.cloud_model_provider == "openai_compat" ? local.custom_openai_env : {
    LLM_PROVIDER       = "gemini"
    EMBEDDING_PROVIDER = "gemini"
    GEMINI_LLM_MODEL   = var.cloud_gemini_llm_model
    GEMINI_EMBED_MODEL = var.cloud_gemini_embed_model
    VERTEX_AI_PROJECT  = var.project_id
    VERTEX_AI_LOCATION = var.region
    # The embedding model needs a single region, Gemini 4 a multi-region.
    VERTEX_AI_LLM_LOCATION = var.cloud_gemini_llm_location
    CHAT_DECISION_MODEL    = var.cloud_decision_model
    DOCUMENT_CONNECTIONS   = tostring(var.document_connections)
    EMBEDDING_DIM          = "768"
  }

  model_secret_env = merge(
    try(module.secret_openai_api_key[0].secret_id, null) != null ? {
      OPENAI_API_KEY = {
        secret_id = module.secret_openai_api_key[0].secret_id
        version   = "latest"
      }
    } : {},
    try(module.secret_openai_llm_api_key[0].secret_id, null) != null ? {
      OPENAI_LLM_API_KEY = {
        secret_id = module.secret_openai_llm_api_key[0].secret_id
        version   = "latest"
      }
    } : {},
    try(module.secret_openai_embed_api_key[0].secret_id, null) != null ? {
      OPENAI_EMBED_API_KEY = {
        secret_id = module.secret_openai_embed_api_key[0].secret_id
        version   = "latest"
      }
    } : {}
  )

  shared_env = merge(local.model_env, {
    MAX_FILE_BYTES                = "52428800"
    QUEUE_BACKEND                 = "pubsub"
    GCS_BUCKET                    = module.files_bucket.name
    PUBSUB_PROJECT                = var.project_id
    PUBSUB_TOPIC                  = module.pubsub.topic_name
    GCP_PROJECT_ID                = var.project_id
    WEB_BASE_URL                  = "https://${local.effective_app_domain}"
    API_BASE_URL                  = "https://${local.effective_app_domain}"
    CLOUD_SQL_CONNECTION_NAME     = module.cloud_sql.connection_name
    DATABASE_NAME                 = local.active_database_name
    DATABASE_POOL_SIZE            = "3"
    DATABASE_MAX_OVERFLOW         = "2"
    DATABASE_POOL_RECYCLE_SECONDS = "3300"
    LOG_FORMAT                    = "json"
    LOG_LEVEL                     = "INFO"
    JWT_COOKIE_SECURE             = "true"
    # Agents use a built-in client ID. /register is also a page of the web app.
    MCP_OPEN_REGISTRATION              = "false"
    GOOGLE_DRIVE_CLIENT_ID             = var.google_drive_client_id
    GOOGLE_DRIVE_SYNC_INTERVAL_MINUTES = tostring(var.google_drive_sync_interval_minutes)
    # Pins the first admin to a specific email during the open-register
    # window. Without this, anyone IAP admits could race to become admin.
    BOOTSTRAP_ADMIN_EMAIL = var.bootstrap_admin_email
  })

  shared_secret_env = merge(local.model_secret_env, {
    CONNECTOR_TOKEN_SECRET = {
      secret_id = module.secret_connector_token.secret_id
      version   = "latest"
    }
    GOOGLE_DRIVE_CLIENT_SECRET = {
      secret_id = module.secret_google_drive_client_secret.secret_id
      version   = "latest"
    }
  })

  api_secret_env = merge(local.shared_secret_env, {
    JWT_SECRET = {
      secret_id = module.secret_jwt.secret_id
      version   = "latest"
    }
  })

  # An outside model gets text from Tride anyway, and Private Google Access does not cover
  # its address, also not Gemini's in the EU and US (*.rep.googleapis.com). With private
  # inference nothing may leave, and the model services accept only traffic from this network.
  vpc_egress = var.use_private_inference ? "ALL_TRAFFIC" : "PRIVATE_RANGES_ONLY"

  api_image       = "${module.artifact_registry.image_prefix}/api:${var.image_tag}"
  worker_image    = "${module.artifact_registry.image_prefix}/api:${var.image_tag}"
  web_image       = "${module.artifact_registry.image_prefix}/web:${var.web_image_tag}"
  inference_image = "${module.artifact_registry.image_prefix}/inference:${var.inference_image_tag}"
  embed_image     = "${module.artifact_registry.image_prefix}/embed:${var.embed_image_tag}"
  parse_image     = "${module.artifact_registry.image_prefix}/parse:${var.parse_image_tag}"
}

# --- Cloud Run services ---

resource "google_cloud_run_v2_job" "migrate" {
  project  = var.project_id
  location = var.region
  name     = "migrate"

  template {
    template {
      service_account = module.iam.api_sa_email
      timeout         = "600s"

      vpc_access {
        egress = "PRIVATE_RANGES_ONLY"
        network_interfaces {
          network    = google_compute_network.private.name
          subnetwork = google_compute_subnetwork.serverless.name
        }
      }

      containers {
        image   = local.api_image
        command = ["sh"]
        args = [
          "-c",
          # Direct .venv invocation instead of `uv run` to skip the
          # workspace re-check on every job execution (saves ~30s).
          "cd python-packages/engine && /workspace/.venv/bin/alembic upgrade head",
        ]

        resources {
          limits = {
            cpu    = "1"
            memory = "512Mi"
          }
        }

        dynamic "env" {
          for_each = merge(local.shared_env, {
            DATABASE_USER = trimsuffix(module.iam.api_sa_email, ".gserviceaccount.com")
            # Migrations run as api-sa, which owns every table. Grant
            # privileges + default privileges to the other IAM DB users so
            # they can read/write the same schema.
            DATABASE_GRANT_USERS = trimsuffix(module.iam.worker_sa_email, ".gserviceaccount.com")
          })
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.api_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret_id
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      client,
      client_version,
      template[0].template[0].containers[0].image,
    ]
  }

  depends_on = [
    module.cloud_sql,
    module.secret_jwt,
  ]
}

# One tiny request to each configured model, with the network and account of the api. The guided
# setup runs it. Not with private inference, where it would start a GPU.
resource "google_cloud_run_v2_job" "check_model" {
  count    = var.use_private_inference ? 0 : 1
  project  = var.project_id
  location = var.region
  name     = "check-model"

  template {
    template {
      service_account = module.iam.api_sa_email
      timeout         = "90s"
      max_retries     = 0

      vpc_access {
        egress = local.vpc_egress
        network_interfaces {
          network    = google_compute_network.private.name
          subnetwork = google_compute_subnetwork.serverless.name
        }
      }

      containers {
        image   = local.api_image
        command = ["/workspace/.venv/bin/python"]
        args    = ["-m", "api.commands.check_model"]

        resources {
          limits = {
            cpu    = "1"
            memory = "1Gi"
          }
        }

        dynamic "env" {
          for_each = local.shared_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.shared_secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value.secret_id
                version = env.value.version
              }
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      client,
      client_version,
      template[0].template[0].containers[0].image,
    ]
  }

  depends_on = [
    module.secret_connector_token,
    module.secret_google_drive_client_secret,
  ]
}

# api: behind the LB+IAP, no public ingress. The LB is the only
# external entry point.
module "api" {
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.api_name
  image                 = local.api_image
  service_account_email = module.iam.api_sa_email
  ingress               = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  allow_unauthenticated = false # IAP gates this at the LB; service itself stays IAM-protected
  cpu                   = "1"
  # Chat (LangGraph + Gemini SDK + accumulated state per stream) routinely
  # exceeds 512Mi mid-request; OOM-killed instances drop in-flight SSE.
  # 1Gi gives headroom without bumping to 2 vCPU territory.
  memory         = "1Gi"
  concurrency    = 40
  max_instances  = 4
  vpc_network    = google_compute_network.private.name
  vpc_subnetwork = google_compute_subnetwork.serverless.name
  vpc_egress     = local.vpc_egress

  env = merge(local.shared_env, {
    DATABASE_USER = trimsuffix(module.iam.api_sa_email, ".gserviceaccount.com")
    # People sign in with the account that IAP checked. Only this service is behind IAP.
    IAP_PROJECT_NUMBER = data.google_project.this.number
  })
  secret_env = local.api_secret_env

  depends_on = [
    module.cloud_sql,
    module.secret_connector_token,
    module.secret_google_drive_client_secret,
    module.secret_jwt,
  ]
}

# agents: MCP for coding agents, the only service that strangers can reach.
# Google's caller check is off, because agents send a Tride token in the
# Authorization header. Reachable only through the load balancer.
module "agents" {
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.agents_name
  image                 = local.api_image
  service_account_email = module.iam.api_sa_email
  ingress               = "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
  invoker_iam_disabled  = true
  cpu                   = "1"
  memory                = "1Gi"
  concurrency           = 40
  max_instances         = 4
  vpc_network           = google_compute_network.private.name
  vpc_subnetwork        = google_compute_subnetwork.serverless.name
  vpc_egress            = local.vpc_egress

  env = merge(local.shared_env, {
    AGENTS_ONLY   = "true"
    DATABASE_USER = trimsuffix(module.iam.api_sa_email, ".gserviceaccount.com")
  })
  # Without the secret that signs browser sessions.
  secret_env = local.shared_secret_env

  depends_on = [
    module.cloud_sql,
    module.secret_connector_token,
    module.secret_google_drive_client_secret,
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
  cpu_always_allocated  = false
  timeout_seconds       = 600
  vpc_network           = google_compute_network.private.name
  vpc_subnetwork        = google_compute_subnetwork.serverless.name
  vpc_egress            = local.vpc_egress

  env = merge(local.shared_env, {
    INTERNAL_JOBS_ONLY = "true"
    DATABASE_USER      = trimsuffix(module.iam.worker_sa_email, ".gserviceaccount.com")
    PARSE_SERVICE_URL  = module.parse.uri
  })
  secret_env = local.shared_secret_env

  depends_on = [
    module.cloud_sql,
    module.secret_connector_token,
    module.secret_google_drive_client_secret,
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

# inference: GPU-backed vLLM serving Qwen2.5 72B AWQ. ONLY deployed in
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
  cpu                   = "30"
  memory                = "96Gi"
  gpu_type              = "nvidia-rtx-pro-6000"
  concurrency           = 4
  max_instances         = 2
  timeout_seconds       = 600
  cpu_always_allocated  = false # request-based billing
  # Direct VPC + Private Google Access lets the container pull model
  # weights from GCS over Google's internal network (no public egress,
  # ~1-2 GB/s in-region). Required by the GPU best-practices guide.
  # vpc_egress defaults to ALL_TRAFFIC at the module level.
  vpc_network    = google_compute_network.private.name
  vpc_subnetwork = google_compute_subnetwork.serverless.name
  env = {
    MODEL_GCS_URI     = "gs://${module.models_bucket[0].name}/${local.inference_model_gcs_prefix}"
    SERVED_MODEL_NAME = var.inference_served_model_name
    MAX_MODEL_LEN     = tostring(var.inference_max_model_len)
    QUANTIZATION      = var.inference_quantization
  }
  # Startup: ~20-40s weights download from GCS + ~60-90s vLLM VRAM load.
  # 180 * 10s = 30 min failure threshold leaves plenty of headroom.
  startup_probe_path              = "/health"
  startup_probe_timeout_seconds   = 10
  startup_probe_period_seconds    = 10
  startup_probe_failure_threshold = 180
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

# parse: private Docling Cloud Run service. Worker delegates parse+chunk
# here via OIDC so api + worker images stay slim (~200 MB vs 3.2 GB).
module "parse" {
  source                = "../../modules/cloud-run-service"
  project_id            = var.project_id
  region                = var.region
  name                  = local.parse_name
  image                 = local.parse_image
  service_account_email = module.iam.parse_sa_email
  ingress               = "INGRESS_TRAFFIC_ALL"
  allow_unauthenticated = false
  cpu                   = "4"
  memory                = "8Gi"
  concurrency           = 1
  max_instances         = 3
  cpu_always_allocated  = false
  timeout_seconds       = 600
  vpc_network           = google_compute_network.private.name
  vpc_subnetwork        = google_compute_subnetwork.serverless.name

  env = {
    GCS_BUCKET = module.files_bucket.name
    LOG_FORMAT = "json"
    LOG_LEVEL  = "INFO"
  }

  depends_on = [module.files_bucket]
}

# Worker SA needs roles/run.invoker on the parse service to attach OIDC tokens.
resource "google_cloud_run_v2_service_iam_member" "worker_invokes_parse" {
  project    = var.project_id
  location   = var.region
  name       = local.parse_name
  role       = "roles/run.invoker"
  member     = "serviceAccount:${module.iam.worker_sa_email}"
  depends_on = [module.parse]
}

# --- External HTTPS LB + IAP (always; protects api + web) ---

resource "google_compute_global_address" "lb_ip" {
  project = var.project_id
  name    = "tride-lb-ip"
}

resource "google_compute_managed_ssl_certificate" "cert" {
  project = var.project_id
  # A certificate in use cannot be deleted. With its own name for each domain, a new one
  # is created and connected before the old one is removed.
  name = "tride-cert-${substr(sha256(local.effective_app_domain), 0, 8)}"
  managed {
    domains = [local.effective_app_domain]
  }

  lifecycle {
    create_before_destroy = true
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

resource "google_compute_region_network_endpoint_group" "agents_neg" {
  project               = var.project_id
  name                  = "agents-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = local.agents_name
  }
  depends_on = [module.agents]
}

# Limits password guessing and requests to the public agent routes. On this load balancer type Cloud Armor runs before
# IAP, so refused requests reach neither IAP nor Cloud Run. The count is per IP
# address, so people behind one office address share it.
resource "google_compute_security_policy" "api" {
  project     = var.project_id
  name        = "tride-api"
  description = "Limits sign-in attempts and agent requests to the Tride API."

  rule {
    priority    = 1000
    action      = "throttle"
    description = "At most 10 sign-in, registration or activation attempts a minute per IP address"

    match {
      expr {
        # Decoded and lowercased so an encoded path cannot skip the rule.
        # Cloud Armor refuses capture groups, so every group starts with ?:.
        expression = "request.method == 'POST' && request.path.lower().urlDecode().matches('^/v1/auth/(?:login|register|activate)/?$')"
      }
    }

    rate_limit_options {
      conform_action = "allow"
      exceed_action  = "deny(429)"
      enforce_on_key = "IP"

      rate_limit_threshold {
        count        = 10
        interval_sec = 60
      }
    }
  }

  rule {
    priority    = 1100
    action      = "throttle"
    description = "At most 60 agent token requests a minute per IP address"

    match {
      expr {
        expression = "request.path.lower().urlDecode().matches('^/(?:token|revoke)/?$')"
      }
    }

    rate_limit_options {
      conform_action = "allow"
      exceed_action  = "deny(429)"
      enforce_on_key = "IP"

      rate_limit_threshold {
        count        = 60
        interval_sec = 60
      }
    }
  }

  rule {
    priority    = 1200
    action      = "throttle"
    description = "At most 600 agent requests a minute per IP address"

    match {
      expr {
        expression = "request.path.lower().urlDecode().matches('^/(?:mcp|[.]well-known)(?:/.*)?$')"
      }
    }

    rate_limit_options {
      conform_action = "allow"
      exceed_action  = "deny(429)"
      enforce_on_key = "IP"

      rate_limit_threshold {
        count        = 600
        interval_sec = 60
      }
    }
  }

  rule {
    priority    = 2147483647
    action      = "allow"
    description = "Everything else"

    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
  }

  depends_on = [google_project_service.apis]
}

# OAuth client for IAP is managed manually in the GCP console (the
# IAP OAuth Admin API is deprecated since July 2025). Pass the
# credentials in via vars; see variables.tf for the setup runbook.
resource "google_compute_backend_service" "api_backend" {
  project               = var.project_id
  name                  = "api-backend"
  protocol              = "HTTP"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  security_policy       = google_compute_security_policy.api.id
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
  backend {
    group = google_compute_region_network_endpoint_group.web_neg.id
  }

  iap {
    enabled              = true
    oauth2_client_id     = var.iap_oauth_client_id
    oauth2_client_secret = var.iap_oauth_client_secret
  }
}

# No IAP here: agents have no browser. See the agents service.
resource "google_compute_backend_service" "agents_backend" {
  project               = var.project_id
  name                  = "agents-backend"
  protocol              = "HTTP"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  security_policy       = google_compute_security_policy.api.id
  backend {
    group = google_compute_region_network_endpoint_group.agents_neg.id
  }
}

resource "google_compute_url_map" "lb" {
  project         = var.project_id
  name            = "tride-lb"
  default_service = google_compute_backend_service.web_backend.id

  host_rule {
    hosts        = [local.effective_app_domain]
    path_matcher = "main"
  }

  path_matcher {
    name            = "main"
    default_service = google_compute_backend_service.web_backend.id

    # API paths go to api; everything else falls through to the SPA.
    # /authorize starts the approval of an agent in the browser, so it stays
    # behind IAP.
    path_rule {
      paths   = ["/v1/*", "/healthz", "/authorize"]
      service = google_compute_backend_service.api_backend.id
    }

    # The only public paths. Keep /register out: it is a page of the web app.
    path_rule {
      paths   = ["/mcp", "/token", "/revoke", "/.well-known/*"]
      service = google_compute_backend_service.agents_backend.id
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
