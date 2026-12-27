resource "google_pubsub_topic" "this" {
  project = var.project_id
  name    = var.topic_name

  dynamic "message_storage_policy" {
    for_each = length(var.storage_regions) > 0 ? [1] : []
    content {
      allowed_persistence_regions = var.storage_regions
    }
  }
}

resource "google_pubsub_topic_iam_member" "publishers" {
  for_each = toset(var.publisher_sa_emails)
  project  = var.project_id
  topic    = google_pubsub_topic.this.name
  role     = "roles/pubsub.publisher"
  member   = "serviceAccount:${each.value}"
}

resource "google_pubsub_subscription" "worker" {
  project = var.project_id
  name    = var.subscription_name
  topic   = google_pubsub_topic.this.name

  ack_deadline_seconds       = var.ack_deadline_seconds
  message_retention_duration = var.message_retention_duration

  push_config {
    push_endpoint = var.push_endpoint

    oidc_token {
      service_account_email = var.pusher_sa_email
      audience              = var.push_oidc_audience
    }

    attributes = {
      x-goog-version = "v1"
    }
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
}
