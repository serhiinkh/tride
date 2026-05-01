resource "random_password" "db" {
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
    availability_type = "ZONAL"
    disk_size         = 20
    disk_autoresize   = true

    # pgvector ships with Cloud SQL Postgres 16; the alembic migration
    # runs `CREATE EXTENSION vector` on first deploy.
    database_flags {
      name  = "cloudsql.enable_pgvector"
      value = "on"
    }

    # HNSW indexes need to live in shared_buffers for low-latency search.
    # Default is ~25% of RAM; bump explicitly so the budget is documented.
    database_flags {
      name  = "shared_buffers"
      value = "230400" # 8KB pages → ~1.8 GiB
    }

    ip_configuration {
      ipv4_enabled = true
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
  password = random_password.db.result
}
