variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "name" {
  type = string
}

variable "image" {
  type = string
}

variable "service_account_email" {
  type = string
}

variable "ingress" {
  type    = string
  default = "INGRESS_TRAFFIC_ALL"
}

variable "allow_unauthenticated" {
  type    = bool
  default = false
}

variable "invoker_iam_disabled" {
  description = "Skip Google's own check of the caller. For services that check callers themselves, with an Authorization header that Google would refuse."
  type        = bool
  default     = false
}

variable "cpu" {
  type    = string
  default = "1"
}

variable "memory" {
  type    = string
  default = "512Mi"
}

variable "concurrency" {
  type    = number
  default = 80
}

variable "min_instances" {
  type    = number
  default = null
}

variable "max_instances" {
  type    = number
  default = 4
}

variable "cpu_always_allocated" {
  type    = bool
  default = false
}

variable "timeout_seconds" {
  type    = number
  default = 300
}

variable "startup_probe_path" {
  description = "HTTP path for an optional Cloud Run startup probe. Empty disables the explicit probe."
  type        = string
  default     = ""
}

variable "startup_probe_initial_delay_seconds" {
  type    = number
  default = 0
}

variable "startup_probe_timeout_seconds" {
  type    = number
  default = 10
}

variable "startup_probe_period_seconds" {
  type    = number
  default = 10
}

variable "startup_probe_failure_threshold" {
  type    = number
  default = 30
}

variable "env" {
  type    = map(string)
  default = {}
}

variable "secret_env" {
  description = "Map of env var name -> {secret_id, version}. Secret must already grant accessor to service_account_email."
  type = map(object({
    secret_id = string
    version   = string
  }))
  default = {}
}

variable "cloudsql_connection_name" {
  type    = string
  default = ""
}

variable "vpc_network" {
  description = "VPC network for Cloud Run Direct VPC egress. Empty disables VPC egress."
  type        = string
  default     = ""
}

variable "vpc_subnetwork" {
  description = "VPC subnet for Cloud Run Direct VPC egress."
  type        = string
  default     = ""
}

variable "vpc_egress" {
  description = <<-EOT
    Cloud Run VPC egress setting. ALL_TRAFFIC routes every outbound
    request through the VPC interface so Cloud-Run-to-Cloud-Run calls
    in the same project are recognized as internal by the receiver's
    INGRESS_TRAFFIC_INTERNAL_ONLY check, and so traffic to Google APIs
    rides Google's backbone via Private Google Access. Override to
    PRIVATE_RANGES_ONLY only when the service must reach public,
    non-Google endpoints (e.g. api.openai.com) and the VPC has no
    Cloud NAT.
  EOT
  type        = string
  default     = "ALL_TRAFFIC"
}

# --- GPU + large-image support (private inference services) ---

variable "gpu_type" {
  description = <<-EOT
    GPU accelerator type. Empty string = no GPU (default; everything
    we ship today). Valid values today: "nvidia-l4" (24GB, multi-region),
    "nvidia-rtx-pro-6000" (96GB, us-central1 only). Other types may be
    added by GCP; pass-through.
  EOT
  type        = string
  default     = ""
}

variable "ephemeral_storage" {
  description = <<-EOT
    Writable scratch space (tmpfs). Default Cloud Run sizing is fine
    for typical workloads. Bump for containers that write large
    amounts of intermediate data; vLLM/embed services typically don't
    need this. Empty = use Cloud Run default. Format like "32Gi".
  EOT
  type        = string
  default     = ""
}
