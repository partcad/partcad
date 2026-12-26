# Several servers on Google Cloud that are one to whoever uses them, in the network they are in.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/gcp-fleet?ref=<release>

terraform {
  required_version = ">= 1.7.0"
}

variable "project" {
  type        = string
  description = "The project everything is made in."
}

variable "domain" {
  type        = string
  description = "The name of the servers."
  default     = "cad.example.com"
}

variable "certificate" {
  type        = string
  description = "The certificate of that name: a regional one of Certificate Manager's, 'projects/<project>/locations/europe-west4/certificates/<name>'."
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "The networks that may reach them."
  default     = ["10.0.0.0/8"]
}

variable "tokens_secret" {
  type        = string
  description = "The secret with the file of tokens: 'pc server token add default --file tokens', and then 'gcloud secrets create cad-tokens --data-file tokens'."
  default     = "cad-tokens"
}

variable "repository" {
  type        = string
  description = "The repository of the workspace."
  default     = "https://github.com/example/robot.git"
}

provider "google" {
  project = var.project
}

module "cad" {
  source        = "../../modules/gcp-fleet"
  name          = "cad"
  project       = var.project
  region        = "europe-west4"
  domain        = var.domain
  certificate   = var.certificate
  allowed_cidrs = var.allowed_cidrs
  tokens_secret = var.tokens_secret
  instances     = { min = 2, max = 8 }
  workspaces    = [{ name = "robot", git = { url = var.repository, ref = "main", refresh = 300 } }]
  warmup        = ["robot"]

  cache = { create = true, expire_days = 90 }
  # Who may read it from their own machines.
  cache_readers = ["group:cad@example.com"]

  # For everybody with a name, by who they are to Google, and with a certificate Google makes:
  #
  # exposure      = "public"
  # certificate   = ""
  # auth          = ["iap"]
  # tokens_secret = ""
  # iap = {
  #   members              = ["group:cad@example.com"]
  #   programmatic_clients = ["<the desktop client pc remote login logs in as>"]
  # }
  # server_config = { roles = { viewer = ["*"] } }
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
