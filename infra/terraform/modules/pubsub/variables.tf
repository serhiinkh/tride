variable "project_id" {
  type = string
}

variable "topic_name" {
  type    = string
  default = "tride-jobs"
}

variable "storage_regions" {
  description = "Regions that may store messages. Empty allows any region."
  type        = list(string)
  default     = []
}

variable "subscription_name" {
  type    = string
  default = "tride-jobs-worker"
}

variable "push_endpoint" {
  description = "Worker URL + path, e.g. https://worker-xxx.run.app/_internal/jobs"
  type        = string
}

variable "push_oidc_audience" {
  description = "OIDC token audience. Cloud Run validates this against the worker URL."
  type        = string
}

variable "pusher_sa_email" {
  description = "SA the push subscription mints OIDC tokens as. Must have run.invoker on worker."
  type        = string
}

variable "publisher_sa_emails" {
  description = "SAs allowed to publish to the topic (typically the API)."
  type        = list(string)
  default     = []
}

# Big PPTX/PDF parses can take minutes. Push subscriptions allow up to
# 600s (10 min) ack deadline; ingest_job is idempotent so safe under
# at-least-once redelivery.
variable "ack_deadline_seconds" {
  type    = number
  default = 600
}

variable "message_retention_duration" {
  type    = string
  default = "604800s" # 7 days
}
