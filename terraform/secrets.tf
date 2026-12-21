# Secret Manager containers ONLY — never commit secret values into Terraform or Git.
# Populate versions out-of-band via:
#   echo -n "<VALUE>" | gcloud secrets versions add sustainability-advisor-gemini-api-key --data-file=-

resource "google_secret_manager_secret" "gemini_api_key" {
  secret_id = "sustainability-advisor-gemini-api-key"

  labels = {
    app         = var.service_name
    environment = var.environment
  }

  replication {
    auto {}
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_secret_manager_secret" "session_database_url" {
  secret_id = "sustainability-advisor-database-url"

  labels = {
    app         = var.service_name
    environment = var.environment
  }

  replication {
    auto {}
  }

  depends_on = [google_project_service.enabled_apis]
}
