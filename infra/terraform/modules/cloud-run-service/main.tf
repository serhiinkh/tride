resource "google_cloud_run_v2_service" "this" {
  project             = var.project_id
  name                = var.name
  location            = var.region
  ingress             = var.ingress
  deletion_protection = false

  invoker_iam_disabled = var.invoker_iam_disabled

  template {
    service_account                  = var.service_account_email
    timeout                          = "${var.timeout_seconds}s"
    max_instance_request_concurrency = var.concurrency

    # GPU services need a node_selector pointing at the accelerator
    # type; CPU-only services must omit the block entirely (an empty
    # accelerator string is invalid).
    dynamic "node_selector" {
      for_each = var.gpu_type != "" ? [1] : []
      content {
        accelerator = var.gpu_type
      }
    }

    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }

    dynamic "vpc_access" {
      for_each = var.vpc_network != "" ? [1] : []
      content {
        egress = var.vpc_egress
        network_interfaces {
          network    = var.vpc_network
          subnetwork = var.vpc_subnetwork
        }
      }
    }

    # GPU instances need explicit gpu_zonal_redundancy_disabled = true
    # for the single-zone scheduling that the accelerator class
    # constrains us to. CPU-only services skip this entirely.
    gpu_zonal_redundancy_disabled = var.gpu_type != "" ? true : null

    dynamic "volumes" {
      for_each = var.cloudsql_connection_name != "" ? [1] : []
      content {
        name = "cloudsql"
        cloud_sql_instance {
          instances = [var.cloudsql_connection_name]
        }
      }
    }

    containers {
      image = var.image

      resources {
        limits = merge(
          {
            cpu    = var.cpu
            memory = var.memory
          },
          # GPU is requested via the `nvidia.com/gpu` resource limit;
          # combined with node_selector.accelerator above, Cloud Run
          # provisions an instance with the requested accelerator.
          var.gpu_type != "" ? { "nvidia.com/gpu" = "1" } : {},
          var.ephemeral_storage != "" ? { "ephemeral-storage" = var.ephemeral_storage } : {},
        )
        cpu_idle          = var.gpu_type != "" ? false : !var.cpu_always_allocated
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = var.env
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = var.secret_env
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

      dynamic "startup_probe" {
        for_each = var.startup_probe_path != "" ? [1] : []
        content {
          initial_delay_seconds = var.startup_probe_initial_delay_seconds
          timeout_seconds       = var.startup_probe_timeout_seconds
          period_seconds        = var.startup_probe_period_seconds
          failure_threshold     = var.startup_probe_failure_threshold

          http_get {
            path = var.startup_probe_path
            port = 8080
          }
        }
      }

      dynamic "volume_mounts" {
        for_each = var.cloudsql_connection_name != "" ? [1] : []
        content {
          name       = "cloudsql"
          mount_path = "/cloudsql"
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      # Cloud Run v2 normalizes zero-valued scaling fields such as
      # min_instance_count/manual_instance_count and otherwise creates
      # perpetual no-op diffs after apply.
      template[0].scaling[0],
      # Image rollout is handled by Make/gcloud deploy targets. Terraform owns
      # service shape (IAM, env, VPC, scaling), not per-build revisions.
      template[0].containers[0].image,
    ]
  }
}

resource "google_cloud_run_v2_service_iam_member" "public" {
  count    = var.allow_unauthenticated ? 1 : 0
  project  = var.project_id
  location = google_cloud_run_v2_service.this.location
  name     = google_cloud_run_v2_service.this.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}
