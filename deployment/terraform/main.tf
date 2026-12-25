terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

resource "google_cloud_run_v2_service" "travel_concierge" {
  name     = var.service_name
  location = var.region

  template {
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.container_image

      ports {
        container_port = 8080
      }

      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "TRUE"
      }

      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }

      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.region
      }

      env {
        name  = "LOG_FORMAT"
        value = "json"
      }

      env {
        name  = "OTEL_EXPORTER"
        value = "console"
      }

      liveness_probe {
        http_get {
          path = "/healthz"
        }
      }
    }
  }
}

output "service_url" {
  description = "HTTPS endpoint of the deployed Cloud Run service."
  value       = google_cloud_run_v2_service.travel_concierge.uri
}
