# Nobody signs in with it. The services use their own Google accounts.
ephemeral "random_password" "db" {
  length  = 32
  special = false
}

resource "google_sql_database_instance" "this" {
  project             = var.project_id
  name                = var.name
  region              = var.region
  database_version    = var.database_version
  deletion_protection = var.deletion_protection

  settings {
    tier              = var.tier
    edition           = var.edition
    activation_policy = var.activation_policy
    availability_type = var.availability_type
    disk_size         = 20
    disk_autoresize   = true

    # The setting above only stops Terraform. This one also stops the console and gcloud.
    deletion_protection_enabled = var.deletion_protection

    # Daily backups for seven days, and recovery to any moment in between. They
    # stay in the region of the database, so EU data stays in the EU.
    backup_configuration {
      enabled                        = true
      point_in_time_recovery_enabled = true
      transaction_log_retention_days = 7
      location                       = var.region
      start_time                     = "03:00"

      backup_retention_settings {
        retained_backups = 7
      }
    }

    database_flags {
      name  = "cloudsql.iam_authentication"
      value = "on"
    }

    # Keyword search uses BM25 from pg_textsearch, which needs PostgreSQL 17 or 18.
    database_flags {
      name  = "cloudsql.enable_pg_textsearch"
      value = "on"
    }

    dynamic "database_flags" {
      for_each = var.shared_buffers_pages == null ? [] : [var.shared_buffers_pages]
      content {
        name  = "shared_buffers"
        value = tostring(database_flags.value)
      }
    }

    ip_configuration {
      ipv4_enabled                                  = var.public_ipv4_enabled
      private_network                               = var.private_network != "" ? var.private_network : null
      enable_private_path_for_google_cloud_services = var.private_network != "" ? var.enable_private_path_for_google_cloud_services : null
      ssl_mode                                      = var.ssl_mode
    }
  }
}

resource "google_sql_database" "db" {
  project  = var.project_id
  instance = google_sql_database_instance.this.name
  name     = var.database_name
}

resource "google_sql_user" "user" {
  project  = var.project_id
  instance = google_sql_database_instance.this.name
  name     = var.database_user

  # Not saved in the state. A new number sets a new password.
  password_wo         = ephemeral.random_password.db.result
  password_wo_version = 1
}

resource "google_sql_user" "iam_service_account_users" {
  for_each = toset(var.iam_service_account_emails)

  project        = var.project_id
  instance       = google_sql_database_instance.this.name
  name           = trimsuffix(each.value, ".gserviceaccount.com")
  type           = "CLOUD_IAM_SERVICE_ACCOUNT"
  database_roles = ["cloudsqlsuperuser"]
}
