output "instance_name" {
  value = google_sql_database_instance.this.name
}

output "connection_name" {
  value = google_sql_database_instance.this.connection_name
}

output "tier" {
  value = google_sql_database_instance.this.settings[0].tier
}

output "database_name" {
  value = google_sql_database.db.name
}

output "user" {
  value = google_sql_user.user.name
}

output "iam_service_account_users" {
  value = {
    for email, user in google_sql_user.iam_service_account_users : email => user.name
  }
}

output "password" {
  value     = random_password.db.result
  sensitive = true
}

output "public_ip" {
  value = google_sql_database_instance.this.public_ip_address
}

output "private_ip" {
  value = google_sql_database_instance.this.private_ip_address
}
