resource "google_service_account" "advisor_runtime" {
  account_id   = "greenshift-advisor-sa"
  display_name = "GreenShift Cloud Sustainability Advisor Runtime SA"
  description  = "Least-privilege runtime identity for Cloud Run and Vertex AI Agent Engine."

  depends_on = [google_project_service.enabled_apis]
}

locals {
  runtime_iam_roles = [
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/discoveryengine.viewer",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/secretmanager.secretAccessor",
  ]
}

resource "google_project_iam_member" "advisor_runtime_roles" {
  for_each = toset(local.runtime_iam_roles)
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.advisor_runtime.email}"
}

resource "google_storage_bucket_iam_member" "reports_bucket_writer" {
  bucket = google_storage_bucket.executive_reports.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.advisor_runtime.email}"
}
