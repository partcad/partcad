# Several servers on Azure that are one to whoever uses them, in the network they are in.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/azure-fleet?ref=<release>

terraform {
  required_version = ">= 1.7.0"
}

variable "subscription_id" {
  type        = string
  description = "The subscription everything is made in."
}

variable "ssh_public_key" {
  type        = string
  description = "The key of the machines' administrator."
}

variable "domain" {
  type        = string
  description = "The name of the servers."
  default     = "cad.example.com"
}

variable "key_vault" {
  type = object({
    name                = string
    resource_group_name = string
  })
  description = "The key vault with the certificate and the tokens."
}

variable "certificate" {
  type        = string
  description = "The certificate of that name, by its name in the vault."
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "The networks that may reach them."
  default     = ["10.0.0.0/8"]
}

variable "tokens_secret" {
  type        = string
  description = "The secret of the vault with the file of tokens: 'pc server token add default --file tokens', and then 'az keyvault secret set --vault-name <vault> --name cad-tokens --file tokens'."
  default     = "cad-tokens"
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

module "cad" {
  source         = "../../modules/azure-fleet"
  name           = "cad"
  location       = "westeurope"
  domain         = var.domain
  key_vault      = var.key_vault
  certificate    = var.certificate
  allowed_cidrs  = var.allowed_cidrs
  tokens_secret  = var.tokens_secret
  ssh_public_key = var.ssh_public_key
  instances      = { min = 2, max = 8 }
  workspaces     = [{ name = "robot", git = { url = var.repository, ref = "main", refresh = 300 } }]
  warmup         = ["robot"]

  cache = { create = true, expire_days = 90 }
  # Who may read it from their own machines, by their object ids.
  cache_readers = []

  # For the people of the tenant, by who they are to it:
  #
  # auth          = ["entra"]
  # tokens_secret = ""
  # entra_roles   = { viewer = ["<the object id of a group>"] }
}

output "url" {
  value = module.cad.url
}

output "address" {
  value = module.cad.address
}

output "cache_url" {
  value = module.cad.cache_url
}
