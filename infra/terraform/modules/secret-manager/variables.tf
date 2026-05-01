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

variable "accessor_sa_emails" {
  type    = list(string)
  default = []
}
