# A server for one team on an EKS cluster that is there, reached by 'kubectl port-forward'.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/aws-eks?ref=<release>
#
# The Secret with the token file is made first, by whoever then has the token:
#
#   pc server token add default --file tokens          # prints the token, once
#   kubectl create namespace partcad
#   kubectl create secret generic partcad --namespace partcad --from-file=tokens

terraform {
  required_version = ">= 1.7.0"
}

variable "region" {
  type        = string
  description = "The region of the cluster."
}

variable "cluster" {
  type        = string
  description = "Its name."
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

provider "aws" {
  region = var.region
}

# As 'kubectl' reaches the cluster, so that no credential of it is read into Terraform's state.
provider "helm" {
  kubernetes = {
    config_path    = "~/.kube/config"
    config_context = var.context
  }
}

module "partcad" {
  source       = "../../modules/aws-eks"
  cluster_name = var.cluster
  workspaces   = [{ name = "robot", git = { url = var.repository } }]
  token_secret = { name = "partcad" }

  # For everybody with a name and a certificate, by who they are to your identity provider:
  #
  # exposure                 = "public"
  # domain                   = "partcad.example.com"
  # certificate_arn          = "arn:aws:acm:..."
  # load_balancer_subnet_ids = ["subnet-...", "subnet-..."]
  # auth                     = ["oidc"]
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
