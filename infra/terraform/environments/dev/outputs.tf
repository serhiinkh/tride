output "api_url" {
  value = module.api.uri
}

output "worker_url" {
  value = module.worker.uri
}

output "image_repository" {
  value = "${module.artifact_registry.image_prefix}/rag"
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
