# A CAD acceleration cluster for an organization on AWS: machines that come and go with the work,
# and a cache in S3 that all of them and every engineer's own PartCAD read. The tutorial in
# docs/source/server/tutorial_aws_cluster.rst goes through it.
# Outside of this repository the source is
#   git::https://github.com/partcad/partcad.git//server/terraform/modules/aws-fleet?ref=<release>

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
  description = "The name of the cluster."
  default     = "cad.example.com"
}

variable "certificate_arn" {
  type        = string
  description = "The ACM certificate of that name, in that region."
}

variable "zone_id" {
  type        = string
  description = "The Route 53 zone the name is made in; without it you lead the name to the output 'address' yourself."
  default     = ""
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "The networks that may reach it."
  default     = ["10.0.0.0/8"]
}

variable "tokens_secret" {
  type        = string
  description = "The secret with the file of tokens, for CI: see the tutorial's step 5. Without it there are none."
  default     = ""
}

variable "config_secret" {
  type        = string
  description = "The secret with the credential of private repositories: see the tutorial's 'Before you start'."
  default     = ""
}

variable "repository" {
  type        = string
  description = "The repository of the workspace."
  default     = "https://github.com/example/robot.git"
}

provider "aws" {
  region = var.region
}

module "cad" {
  source = "../../modules/aws-fleet"

  name            = "cad"
  domain          = var.domain
  certificate_arn = var.certificate_arn
  zone_id         = var.zone_id

  # Who can reach it: "private" is the networks you name, "public" is everybody who can prove who they are.
  exposure      = "private"
  allowed_cidrs = var.allowed_cidrs

  # The machines. A daemon uses every core it has, so one machine serves several people at once and a
  # bigger one builds an assembly faster.
  instance_type = "c7i.4xlarge"
  instances     = { min = 2, max = 8 }

  # What it serves: your repositories, each at the branch people review, looked at every five minutes.
  workspaces = [
    { name = "robot", git = { url = var.repository, ref = "main", refresh = 300 } },
  ]
  config_secret = var.config_secret
  # Opened on a new machine before it takes anybody: cloned, loaded, its sandboxes built.
  warmup = ["robot"]

  # Who is calling, and what they may do.
  auth          = concat(["oidc"], var.tokens_secret == "" ? [] : ["token"])
  tokens_secret = var.tokens_secret
  oidc = [{
    alias     = "corp"
    issuer    = "https://id.example.com"
    audiences = ["partcad"]
    clientId  = "<what pc remote login logs in as>"
    claims    = { groups = "groups" }
  }]
  server_config = {
    roles = merge(
      { viewer = ["group:engineering"], administrator = ["group:cad-admins"] },
      # The job that asks for everything when a branch is merged.
      var.tokens_secret == "" ? {} : { editor = ["token:ci"] },
    )
  }

  # The cache: a new bucket, emptied of what is older than ninety days. To use a bucket you have:
  #   cache = { bucket = "acme-cad-cache", prefix = "partcad/" }
  cache = { create = true, expire_days = 90 }
  # Who may read it from their own machines: the roles your people have in AWS.
  cache_readers = ["arn:aws:iam::111122223333:role/Engineering"]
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

output "cache_reader_role" {
  value = module.cad.cache_reader_role
}
