# A server for one team on Google Cloud that nobody reaches but through IAP's tunnel.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/gcp-vm?ref=<release>

terraform {
  required_version = ">= 1.7.0"
}

variable "project" {
  type        = string
  description = "The project everything is made in."
}

variable "repository" {
  type        = string
  description = "The repository of the workspace."
  default     = "https://github.com/example/robot.git"
}

provider "google" {
  project = var.project
}

module "partcad" {
  source     = "../../modules/gcp-vm"
  project    = var.project
  zone       = "europe-west4-a"
  workspaces = [{ name = "robot", git = { url = var.repository } }]

  # For everybody with a name and a certificate, by who they are to Google:
  #
  # exposure = "public"
  # domain   = "partcad.example.com"
  # auth     = ["iap"]
  # iap = {
  #   members              = ["group:cad@example.com"]
  #   programmatic_clients = ["<the desktop client pc remote login logs in as>"]
  # }
  # server_config = { roles = { editor = ["*"] } }

  # What it builds, kept in a bucket that these may read from their own machines:
  #
  # cache         = { create = true, expire_days = 90 }
  # cache_readers = ["group:cad@example.com"]
}

output "url" {
  value = module.partcad.url
}

output "tunnel" {
  value = module.partcad.tunnel
}

output "token_secret" {
  value = module.partcad.token_secret
}
