variable "project_id" {
  description = "Google Cloud project ID for deploying the synthetic travel concierge demo."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Cloud Run."
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run service name."
  type        = string
  default     = "smart-travel-budget-concierge"
}

variable "container_image" {
  description = "Artifact Registry container image URI built from this repository's Dockerfile."
  type        = string
}
