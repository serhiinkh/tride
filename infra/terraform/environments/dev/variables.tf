variable "project_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "env" {
  type    = string
  default = "dev"
}

variable "gemini_api_key" {
  description = "Pasted into Secret Manager. Empty on first apply is fine; set before deploying images."
  type        = string
  sensitive   = true
  default     = ""
}

variable "image_tag" {
  description = "Tag of the rag image in Artifact Registry. Defaults to a placeholder so the first apply can create infra before any image is built."
  type        = string
  default     = "bootstrap"
}
