output "lb_ip" {
  description = "Public IP address of the External HTTPS LB."
  value       = google_compute_global_address.lb_ip.address
}

output "app_domain" {
  description = "Effective app domain. Uses var.app_domain when set, otherwise derives a nip.io hostname from lb_ip."
  value       = local.effective_app_domain
}

output "app_url" {
  description = "Public app URL once DNS resolves."
  value       = "https://${local.effective_app_domain}"
}

output "api_url" {
  description = "Cloud Run service URL for the api (internal only; reach via the LB)."
  value       = module.api.uri
}

output "mcp_url" {
  description = "Address for agents."
  value       = "https://${local.effective_app_domain}/mcp"
}

output "worker_url" {
  description = "Cloud Run service URL for the worker (internal only)."
  value       = module.worker.uri
}

output "migration_job" {
  description = "Cloud Run job name for Alembic migrations. Execute after deploying a new api image."
  value       = google_cloud_run_v2_job.migrate.name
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

output "cloud_sql_private_ip" {
  value = module.cloud_sql.private_ip
}

output "cloud_sql_tier" {
  value = module.cloud_sql.tier
}

output "private_network" {
  value = google_compute_network.private.name
}

output "serverless_subnetwork" {
  value = google_compute_subnetwork.serverless.name
}

output "pubsub_topic" {
  value = module.pubsub.topic_name
}
