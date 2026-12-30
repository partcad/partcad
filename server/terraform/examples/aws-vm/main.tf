# A server for one team on AWS that nobody reaches but through Session Manager.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/aws-vm?ref=<release>

terraform {
  required_version = ">= 1.7.0"
}

variable "region" {
  type        = string
  description = "The region everything is made in."
  default     = "eu-central-1"
}

variable "repository" {
  type        = string
  description = "The repository of the workspace."
  default     = "https://github.com/example/robot.git"
}

provider "aws" {
  region = var.region
}

module "partcad" {
  source     = "../../modules/aws-vm"
  workspaces = [{ name = "robot", git = { url = var.repository } }]

  # For everybody with a name and a certificate, by who they are to your identity provider:
  #
  # exposure        = "public"
  # domain          = "partcad.example.com"
  # certificate_arn = "arn:aws:acm:..."
  # auth            = ["oidc"]
  # oidc = [{
  #   alias     = "corp"
  #   issuer    = "https://id.example.com"
  #   audiences = ["partcad"]
  #   clientId  = "<what pc remote login logs in as>"
  #   claims    = { groups = "groups" }
  # }]
  # server_config = { roles = { editor = ["group:cad"] } }

  # What it builds, kept in a bucket that these may read from their own machines:
  #
  # cache         = { create = true, expire_days = 90 }
  # cache_readers = ["arn:aws:iam::123456789012:role/cad"]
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
