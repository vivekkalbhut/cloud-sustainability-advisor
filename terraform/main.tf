terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }

  # Optional remote GCS backend for team CI/CD state locking:
  # backend "gcs" {
  #   bucket = "your-terraform-state-bucket"
  #   prefix = "cloud-sustainability-advisor/state"
  # }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
