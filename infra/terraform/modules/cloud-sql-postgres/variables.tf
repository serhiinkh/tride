variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "name" {
  type    = string
  default = "tride-pg"
}

# db-g1-small is the smallest practical default for this dev stack. It is
# cheaper than a custom 2 vCPU / 7.5 GiB instance, but still less cramped
# than db-f1-micro for pgvector, migrations, and background ingestion.
# Size up for larger corpora or production loads.
variable "tier" {
  type    = string
  default = "db-custom-2-8192"
}

variable "availability_type" {
  description = "ZONAL, or REGIONAL for a standby in a second zone."
  type        = string
  default     = "ZONAL"
}

variable "edition" {
  type    = string
  default = "ENTERPRISE"
}

variable "database_name" {
  type    = string
  default = "tride"
}

variable "database_user" {
  type    = string
  default = "tride"
}

variable "iam_service_account_emails" {
  description = "Service accounts allowed to log in using Cloud SQL IAM database authentication."
  type        = list(string)
  default     = []
}

variable "public_ipv4_enabled" {
  description = "Whether Cloud SQL gets a public IPv4 address."
  type        = bool
  default     = false
}

variable "private_network" {
  description = "VPC network self link/id used for Cloud SQL private IP. Empty disables private IP."
  type        = string
  default     = ""
}

variable "enable_private_path_for_google_cloud_services" {
  description = "Allow other Google Cloud services to access Cloud SQL over private IP."
  type        = bool
  default     = true
}

variable "shared_buffers_pages" {
  description = "Optional PostgreSQL shared_buffers value in 8KB pages. Leave null on small shared-core instances."
  type        = number
  default     = null
}

variable "database_version" {
  type    = string
  default = "POSTGRES_18"
}

variable "deletion_protection" {
  type    = bool
  default = true
}

variable "activation_policy" {
  description = "Controls whether Cloud SQL is running. ALWAYS = normal; NEVER = instance stopped (saves compute cost, storage still billed). Use NEVER to pause a dev instance without losing data."
  type        = string
  default     = "ALWAYS"

  validation {
    condition     = contains(["ALWAYS", "NEVER"], var.activation_policy)
    error_message = "activation_policy must be ALWAYS or NEVER."
  }
}

variable "ssl_mode" {
  description = "Cloud SQL SSL mode. ENCRYPTED_ONLY requires TLS but delegates cert management to the Cloud SQL connector. TRUSTED_CLIENT_CERTIFICATE_REQUIRED additionally verifies client certs."
  type        = string
  default     = "ENCRYPTED_ONLY"

  validation {
    condition     = contains(["ALLOW_UNENCRYPTED_AND_ENCRYPTED", "ENCRYPTED_ONLY", "TRUSTED_CLIENT_CERTIFICATE_REQUIRED"], var.ssl_mode)
    error_message = "ssl_mode must be one of: ALLOW_UNENCRYPTED_AND_ENCRYPTED, ENCRYPTED_ONLY, TRUSTED_CLIENT_CERTIFICATE_REQUIRED."
  }
}
