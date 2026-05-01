variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "name" {
  type    = string
  default = "rag-pg"
}

# db-custom-2-7680 → 7.5 GB RAM. Cloud SQL Postgres allocates ~25% to
# shared_buffers (~1.8 GB), enough to hold an HNSW index for ~1M chunks
# at 768 dims. Size up for production loads.
variable "tier" {
  type    = string
  default = "db-custom-2-7680"
}

variable "database_name" {
  type    = string
  default = "rag"
}

variable "database_user" {
  type    = string
  default = "rag"
}

variable "database_version" {
  type    = string
  default = "POSTGRES_16"
}

variable "deletion_protection" {
  type    = bool
  default = false
}
