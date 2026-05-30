variable "project_id" {
  type = string
}

variable "region" {
  type = string
}

variable "repository_id" {
  type    = string
  default = "tride"
}

variable "reader_sa_emails" {
  type    = list(string)
  default = []
}
