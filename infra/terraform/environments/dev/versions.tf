terraform {
  required_version = ">= 1.11"

  backend "gcs" {}

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 7.0"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "~> 7.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }
}

# user_project_override + billing_project attach an `x-goog-user-project`
# header to every API call so quota and billing route to var.project_id
# instead of Google's default API-client project. Required when applying
# with user ADC credentials (`gcloud auth application-default login`) -
# without it, APIs like apikeys.googleapis.com return SERVICE_DISABLED.
provider "google" {
  project               = var.project_id
  region                = var.region
  billing_project       = var.project_id
  user_project_override = true
}

provider "google-beta" {
  project               = var.project_id
  region                = var.region
  billing_project       = var.project_id
  user_project_override = true
}
