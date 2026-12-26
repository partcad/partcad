# A server for one team on a GKE cluster that is there, reached by 'kubectl port-forward'.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/gcp-gke?ref=<release>
#
# The Secret with the token file is made first, by whoever then has the token:
#
#   pc server token add default --file tokens          # prints the token, once
#   kubectl create namespace partcad
#   kubectl create secret generic partcad --namespace partcad --from-file=tokens

terraform {
  required_version = ">= 1.7.0"
}

variable "project" {
  type        = string
  description = "The project of the cluster."
}

variable "context" {
  type        = string
  description = "The cluster, as your 'kubectl' knows it ('kubectl config get-contexts')."
}

variable "repository" {
  type        = string
  description = "The repository of the workspace."
  default     = "https://github.com/example/robot.git"
}

# For IAP, whose second apply names what GKE made at the first: see the module's README.
variable "backend_service" {
  type        = string
  description = "With IAP: the backend service GKE made, once it is there."
  default     = ""
}

provider "google" {
  project = var.project
}

# As 'kubectl' reaches the cluster, so that no credential of it is read into Terraform's state.
provider "helm" {
  kubernetes = {
    config_path    = "~/.kube/config"
    config_context = var.context
  }
}

module "partcad" {
  source       = "../../modules/gcp-gke"
  project      = var.project
  workspaces   = [{ name = "robot", git = { url = var.repository } }]
  token_secret = { name = "partcad" }

  # For everybody with a name and a certificate, by who they are to Google. Applied once, the
  # output 'backend_service' says how to find what GKE made; named in 'iap' and applied again,
  # people are let through.
  #
  # exposure = "public"
  # domain   = "partcad.example.com"
  # auth     = ["iap"]
  # iap = {
  #   members              = ["group:cad@example.com"]
  #   programmatic_clients = ["<the desktop client pc remote login logs in as>"]
  #   backend_service      = var.backend_service
  # }
  # server_config = { roles = { editor = ["*"] } }

  # What it builds, kept in a bucket that these may read from their own machines:
  #
  # cache         = { create = true, location = "europe-west4" }
  # cache_readers = ["group:cad@example.com"]
}

output "url" {
  value = module.partcad.url
}

output "tunnel" {
  value = module.partcad.tunnel
}
