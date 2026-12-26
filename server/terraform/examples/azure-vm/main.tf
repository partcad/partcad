# A server for one team on Azure that nobody reaches but through a Bastion.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/azure-vm?ref=<release>

terraform {
  required_version = ">= 1.7.0"
}

variable "subscription_id" {
  type        = string
  description = "The subscription everything is made in."
}

variable "me" {
  type        = string
  description = "Your own object id ('az ad signed-in-user show --query id'): who may log in to the machine and read the token."
}

variable "ssh_public_key" {
  type        = string
  description = "The key of the machine's administrator."
}

variable "repository" {
  type        = string
  description = "The repository of the workspace."
  default     = "https://github.com/example/robot.git"
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

provider "azuread" {}

module "partcad" {
  source         = "../../modules/azure-vm"
  location       = "westeurope"
  ssh_public_key = var.ssh_public_key
  ssh_users      = [var.me]
  token_readers  = [var.me]
  workspaces     = [{ name = "robot", git = { url = var.repository } }]

  # For the people of the tenant, with a name:
  #
  # exposure      = "public"
  # domain        = "partcad.example.com"
  # allowed_cidrs = ["198.51.100.0/24"]
  # auth          = ["entra"]
  # entra_roles   = { editor = ["<the object id of a group>"] }

  # What it builds, kept in a storage account that these may read from their own machines, by
  # their object ids:
  #
  # cache         = { create = true, expire_days = 90 }
  # cache_readers = ["00000000-0000-0000-0000-000000000000"]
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
