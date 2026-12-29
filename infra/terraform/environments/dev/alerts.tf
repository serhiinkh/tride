# An email when Tride gives up on a background job.

locals {
  alert_email = var.alert_email != "" ? var.alert_email : var.bootstrap_admin_email
}

resource "google_monitoring_notification_channel" "admin" {
  count = local.alert_email != "" ? 1 : 0

  project      = var.project_id
  display_name = "Tride admin"
  type         = "email"
  labels       = { email_address = local.alert_email }

  depends_on = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "failed_jobs" {
  count = local.alert_email != "" ? 1 : 0

  project      = var.project_id
  display_name = "Tride gave up on a background job"
  combiner     = "OR"

  conditions {
    display_name = "A job failed every time"
    condition_matched_log {
      # The text is GAVE_UP in engine/queues/runner.py.
      filter = <<-EOT
        resource.type="cloud_run_revision"
        resource.labels.service_name="${local.worker_name}"
        severity=ERROR
        jsonPayload.message:"background job given up"
      EOT
    }
  }

  alert_strategy {
    auto_close = "86400s"
    # One email an hour is enough when many jobs fail for the same reason.
    notification_rate_limit {
      period = "3600s"
    }
  }

  documentation {
    mime_type = "text/markdown"
    content   = <<-EOT
      Tride tried a background job several times and stopped. The log entry names the job, and
      the entries before it show the error. Fix the cause first. A file can be retried in its
      project. Tride repeats most other jobs by itself, see Administration, System.
    EOT
  }

  notification_channels = [google_monitoring_notification_channel.admin[0].name]

  depends_on = [google_project_service.apis]
}
