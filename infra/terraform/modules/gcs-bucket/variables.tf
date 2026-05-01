variable "project_id" {
  type = string
}

variable "name" {
  type = string
}

variable "location" {
  type = string
}

variable "reader_sa_emails" {
  type    = list(string)
  default = []
}

variable "writer_sa_emails" {
  type    = list(string)
  default = []
}

variable "force_destroy" {
  type    = bool
  default = false
}
