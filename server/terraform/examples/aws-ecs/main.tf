# A server for one team as a Fargate task, in a VPC of its own, for the addresses that are named.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/aws-ecs?ref=<release>
#
# The secret with the token file is made first, by whoever then has the token:
#
#   pc server token add default --file tokens          # prints the token, once
#   aws secretsmanager create-secret --name partcad-tokens --secret-string file://tokens

terraform {
  required_version = ">= 1.7.0"
}

variable "region" {
  type        = string
  description = "The region everything is made in."
  default     = "eu-central-1"
}

variable "domain" {
  type        = string
  description = "The name of the server."
}

variable "certificate_arn" {
  type        = string
  description = "The ACM certificate of that name."
}

variable "zone_id" {
  type        = string
  description = "The Route 53 zone to make the name in."
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach it."
}

variable "token_secret_arn" {
  type        = string
  description = "The secret with the token file."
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
  source           = "../../modules/aws-ecs"
  exposure         = "public"
  domain           = var.domain
  certificate_arn  = var.certificate_arn
  zone_id          = var.zone_id
  allowed_cidrs    = var.allowed_cidrs
  token_secret_arn = var.token_secret_arn
  workspaces       = [{ name = "robot", git = { url = var.repository } }]

  # What it builds, kept in a bucket that these may read from their own machines:
  #
  # cache         = { create = true, expire_days = 90 }
  # cache_readers = ["arn:aws:iam::123456789012:role/cad"]
}

output "url" {
  value = module.partcad.url
}
