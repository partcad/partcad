variable "auth" {
  type        = list(string)
  description = "What the server takes as proof of who is calling: 'token', 'oidc'."
  default     = ["token"]

  validation {
    condition     = length(var.auth) > 0 && alltrue([for name in var.auth : contains(["token", "oidc"], name)])
    error_message = "auth is a list of 'token' and 'oidc'."
  }
}

variable "exposure" {
  type        = string
  description = "Who can reach the server: 'none' (nobody but through Session Manager), 'private' (the VPC it is in, by an internal load balancer) or 'public' (an internet-facing one)."
  default     = "none"

  validation {
    condition     = contains(["none", "private", "public"], var.exposure)
    error_message = "exposure is 'none', 'private' or 'public'."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach the load balancer: with 'private' the ranges of the network (needed), with 'public' empty for everybody."
  default     = []
}

variable "certificate_arn" {
  type        = string
  description = "The ACM certificate of 'domain'. Needed unless 'exposure' is 'none'."
  default     = ""
}

variable "zone_id" {
  type        = string
  description = "The Route 53 zone to make 'domain' in. Without it, leading the name to 'address' is yours."
  default     = ""
}

variable "network" {
  type = object({
    vpc_id                   = string
    subnet_id                = string
    load_balancer_subnet_ids = optional(list(string), [])
  })
  description = "The network to be in: the machine's subnet, which has to lead to the internet, and two of different zones for a load balancer. Without it a VPC is made."
  default     = null
}

variable "instance_type" {
  type        = string
  description = "The machine: CAD is processor and memory. An x86-64 one."
  default     = "m7i.xlarge"
}

variable "load_balancer_jwt" {
  type = object({
    issuer        = string
    jwks_endpoint = string
  })
  description = "Have the load balancer verify the bearer token of one RS256 issuer as well, before the server does. A client then has to be told of its identity provider ('pc remote add --issuer --client-id'), since the server cannot be asked."
  default     = null
}

variable "tags" {
  type        = map(string)
  description = "On everything."
  default     = {}
}
