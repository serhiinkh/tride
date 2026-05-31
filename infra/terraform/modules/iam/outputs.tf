output "api_sa_email" {
  value = google_service_account.api.email
}

output "worker_sa_email" {
  value = google_service_account.worker.email
}

output "pubsub_pusher_sa_email" {
  value = google_service_account.pubsub_pusher.email
}

output "web_sa_email" {
  value = google_service_account.web.email
}

output "inference_sa_email" {
  value = google_service_account.inference.email
}

output "embed_sa_email" {
  value = google_service_account.embed.email
}

output "parse_sa_email" {
  value = google_service_account.parse.email
}
