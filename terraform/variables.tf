variable "project_id" {
  description = "Google Cloud project ID hosting the Cloud Sustainability Advisor."
  type        = string
}

variable "region" {
  description = "Low-carbon Google Cloud deployment region (default: us-west1 Oregon)."
  type        = string
  default     = "us-west1"
}

variable "environment" {
  description = "Deployment environment label (dev, staging, production)."
  type        = string
  default     = "production"

  validation {
    condition     = contains(["dev", "staging", "production"], var.environment)
    error_message = "environment must be one of: dev, staging, production."
  }
}

variable "service_name" {
  description = "Base name for Cloud Run service, Artifact Registry, and service account."
  type        = string
  default     = "greenshift-sustainability-advisor"
}

variable "container_image" {
  description = "Container image URI built from the root Dockerfile and pushed to Artifact Registry."
  type        = string
  default     = "us-west1-docker.pkg.dev/PROJECT_ID/greenshift-sustainability-advisor/advisor:latest"
}

variable "vertex_ai_search_datastore_id" {
  description = "Optional Vertex AI Search datastore ID for sustainability RAG benchmarks."
  type        = string
  default     = ""
}

variable "enable_cloud_sql_sessions" {
  description = "Provision a managed Cloud SQL PostgreSQL instance for persistent ADK sessions."
  type        = bool
  default     = false
}

variable "min_instances" {
  description = "Minimum Cloud Run instances (0 scales to zero for GreenOps energy savings)."
  type        = number
  default     = 0
}

variable "max_instances" {
  description = "Maximum Cloud Run instances."
  type        = number
  default     = 5
}
