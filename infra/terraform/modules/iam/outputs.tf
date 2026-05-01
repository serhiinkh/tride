output "api_sa_email" {
  value = google_service_account.api.email
}

output "worker_sa_email" {
  value = google_service_account.worker.email
}

output "pubsub_pusher_sa_email" {
  value = google_service_account.pubsub_pusher.email
}
