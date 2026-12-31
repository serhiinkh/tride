# `make gcp` creates the secret and its versions, so Terraform never holds a value.
# Each service account can read only the secrets it needs, not all of the project.
resource "google_secret_manager_secret_iam_member" "accessors" {
  for_each  = toset(var.accessor_sa_emails)
  project   = var.project_id
  secret_id = var.secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${each.value}"
}
