resource "google_cloud_run_v2_service" "sustainability_advisor" {
  name     = var.service_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.advisor_runtime.email

    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }

    containers {
      image = var.container_image

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "2"
          memory = "2Gi"
        }
      }

      env {
        name  = "APP_ENV"
        value = var.environment
      }
      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "true"
      }
      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }
      env {
        name  = "GCP_LOCATION"
        value = var.region
      }
      env {
        name  = "ENABLE_SECRET_MANAGER"
        value = "true"
      }
      env {
        name  = "ENABLE_CLOUD_DLP"
        value = "true"
      }
      env {
        name  = "ENABLE_CLOUD_TRACE"
        value = "true"
      }
      env {
        name  = "MODEL_FAST"
        value = "gemini-2.5-flash"
      }
      env {
        name  = "MODEL_REASONING"
        value = "gemini-2.5-pro"
      }
      env {
        name  = "SESSION_BACKEND"
        value = var.enable_cloud_sql_sessions ? "postgres" : "sqlite"
      }
      env {
        name  = "BENCHMARK_BACKEND"
        value = var.vertex_ai_search_datastore_id != "" ? "vertex_ai_search" : "local_vector"
      }
      env {
        name  = "VERTEX_AI_SEARCH_DATASTORE_ID"
        value = var.vertex_ai_search_datastore_id
      }
      env {
        name  = "REQUIRE_HITL_FOR_PUBLISH"
        value = "true"
      }
    }
  }

  depends_on = [
    google_project_service.enabled_apis,
    google_project_iam_member.advisor_runtime_roles,
  ]
}
