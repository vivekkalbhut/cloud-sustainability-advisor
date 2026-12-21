output "cloud_run_service_url" {
  description = "HTTPS endpoint for the deployed GreenShift Cloud Sustainability Advisor."
  value       = google_cloud_run_v2_service.sustainability_advisor.uri
}

output "runtime_service_account_email" {
  description = "Least-privilege service account email assigned to the agent runtime."
  value       = google_service_account.advisor_runtime.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry path for pushing advisor container images."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.advisor_containers.repository_id}"
}

output "executive_reports_bucket" {
  description = "GCS bucket storing approved executive sustainability reports."
  value       = google_storage_bucket.executive_reports.name
}

output "secret_ids" {
  description = "Secret Manager resource IDs provisioned for runtime credentials."
  value = {
    gemini_api_key       = google_secret_manager_secret.gemini_api_key.secret_id
    session_database_url = google_secret_manager_secret.session_database_url.secret_id
  }
}
