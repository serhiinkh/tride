variable "project_id" {
  type = string
}

variable "secret_id" {
  type = string
}

variable "secret_value" {
  type      = string
  sensitive = true
}

variable "location" {
  description = "Region that stores the secret. Empty lets Google choose. Changing it replaces the secret."
  type        = string
  default     = ""
}

variable "accessor_sa_emails" {
  type    = list(string)
  default = []
}
