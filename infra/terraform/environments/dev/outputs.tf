output "lb_ip" {
  description = "Public IP address of the External HTTPS LB. Point your app_domain's A record at this."
  value       = google_compute_global_address.lb_ip.address
}

output "app_url" {
  description = "Public app URL once DNS resolves."
  value       = "https://${var.app_domain}"
}

output "api_url" {
  description = "Cloud Run service URL for the api (internal only; reach via the LB)."
  value       = module.api.uri
}

output "worker_url" {
  description = "Cloud Run service URL for the worker (internal only)."
  value       = module.worker.uri
}

output "web_url" {
  description = "Cloud Run service URL for the web (internal only; reach via the LB)."
  value       = module.web.uri
}

output "inference_url" {
  description = "Cloud Run service URL for the private inference (only when use_private_inference=true)."
  value       = var.use_private_inference ? module.inference[0].uri : null
}

output "embed_url" {
  description = "Cloud Run service URL for the private embed (only when use_private_inference=true)."
  value       = var.use_private_inference ? module.embed[0].uri : null
}

output "image_repository" {
  description = "Artifact Registry repo prefix. Full image path is <prefix>/<service>:<tag>."
  value       = module.artifact_registry.image_prefix
}

output "files_bucket" {
  value = module.files_bucket.name
}

output "cloud_sql_connection_name" {
  value = module.cloud_sql.connection_name
}

output "pubsub_topic" {
  value = module.pubsub.topic_name
}
