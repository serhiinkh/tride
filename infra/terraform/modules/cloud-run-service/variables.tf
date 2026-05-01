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
  default = 0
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
