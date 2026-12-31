# Before 0.4.0 Terraform created the secrets and kept their values in its state. It forgets them
# here, and they stay in Secret Manager as they are.

removed {
  from = random_password.jwt_secret

  lifecycle {
    destroy = false
  }
}

removed {
  from = random_password.connector_token_secret

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.cloud_sql.random_password.db

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_jwt.google_secret_manager_secret_version.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_jwt.google_secret_manager_secret.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_connector_token.google_secret_manager_secret_version.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_connector_token.google_secret_manager_secret.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_google_drive_client_secret.google_secret_manager_secret_version.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_google_drive_client_secret.google_secret_manager_secret.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_openai_api_key.google_secret_manager_secret_version.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_openai_api_key.google_secret_manager_secret.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_openai_llm_api_key.google_secret_manager_secret_version.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_openai_llm_api_key.google_secret_manager_secret.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_openai_embed_api_key.google_secret_manager_secret_version.this

  lifecycle {
    destroy = false
  }
}

removed {
  from = module.secret_openai_embed_api_key.google_secret_manager_secret.this

  lifecycle {
    destroy = false
  }
}
