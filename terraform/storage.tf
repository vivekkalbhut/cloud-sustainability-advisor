resource "google_artifact_registry_repository" "advisor_containers" {
  location      = var.region
  repository_id = var.service_name
  description   = "Container images for GreenShift Cloud Sustainability Advisor."
  format        = "DOCKER"

  depends_on = [google_project_service.enabled_apis]
}

resource "google_storage_bucket" "executive_reports" {
  name                        = "${var.project_id}-greenshift-reports-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = false

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      age = 365
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_storage_bucket" "sustainability_benchmarks" {
  name                        = "${var.project_id}-greenshift-benchmarks-${var.environment}"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = false

  depends_on = [google_project_service.enabled_apis]
}

# Optional managed PostgreSQL instance backing ADK `DatabaseSessionService`
resource "google_sql_database_instance" "adk_sessions" {
  count               = var.enable_cloud_sql_sessions ? 1 : 0
  name                = "${var.service_name}-sessions-${var.environment}"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = true

  settings {
    tier = "db-f1-micro"

    backup_configuration {
      enabled = true
    }
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_sql_database" "adk_sessions_db" {
  count    = var.enable_cloud_sql_sessions ? 1 : 0
  name     = "adk_sessions"
  instance = google_sql_database_instance.adk_sessions[0].name
}
