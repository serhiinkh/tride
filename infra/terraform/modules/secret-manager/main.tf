resource "google_secret_manager_secret" "this" {
  project   = var.project_id
  secret_id = var.secret_id

  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_version" "this" {
  secret      = google_secret_manager_secret.this.id
  secret_data = var.secret_value

  lifecycle {
    create_before_destroy = true
  }
}

# Bind accessors at the secret level (not project) so each SA can only
# read the secrets it actually needs.
resource "google_secret_manager_secret_iam_member" "accessors" {
  for_each  = toset(var.accessor_sa_emails)
  project   = var.project_id
  secret_id = google_secret_manager_secret.this.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${each.value}"
}
