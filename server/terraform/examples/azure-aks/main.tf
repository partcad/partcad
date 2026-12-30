# A server for one team on an AKS cluster that is there, reached by 'kubectl port-forward'.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/azure-aks?ref=<release>
#
# The Secret with the token file is made first, by whoever then has the token:
#
#   pc server token add default --file tokens          # prints the token, once
#   kubectl create namespace partcad
#   kubectl create secret generic partcad --namespace partcad --from-file=tokens

terraform {
  required_version = ">= 1.7.0"
}

variable "subscription_id" {
  type        = string
  description = "The subscription of the cluster."
}

variable "resource_group" {
  type        = string
  description = "A resource group for what is made of Azure's."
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

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}

provider "azuread" {}

# As 'kubectl' reaches the cluster, so that no credential of it is read into Terraform's state.
provider "helm" {
  kubernetes = {
    config_path    = "~/.kube/config"
    config_context = var.context
  }
}

module "partcad" {
  source              = "../../modules/azure-aks"
  resource_group_name = var.resource_group
  workspaces          = [{ name = "robot", git = { url = var.repository } }]
  token_secret        = { name = "partcad" }

  # For the people of the tenant, with a name, behind a Gateway of the cluster's:
  #
  # exposure    = "public"
  # domain      = "partcad.example.com"
  # gateway     = { name = "external", namespace = "gateways", cidrs = ["10.225.0.0/24"] }
  # auth        = ["entra"]
  # entra_roles = { editor = ["<the object id of a group>"] }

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
