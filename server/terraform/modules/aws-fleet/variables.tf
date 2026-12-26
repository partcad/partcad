variable "auth" {
  type        = list(string)
  description = "What the servers take as proof of who is calling: 'token', 'oidc'."
  default     = ["token"]

  validation {
    condition     = length(var.auth) > 0 && alltrue([for name in var.auth : contains(["token", "oidc"], name)])
    error_message = "auth is a list of 'token' and 'oidc'."
  }
}

variable "exposure" {
  type        = string
  description = "Who can reach the load balancer: 'private' (the VPC it is in, and what is connected to it) or 'public' (an internet-facing one)."
  default     = "private"

  validation {
    condition     = contains(["private", "public"], var.exposure)
    error_message = "exposure is 'private' or 'public': there is no way to several machines but by their load balancer."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach the load balancer: with 'private' the ranges of the network (needed), with 'public' empty for everybody."
  default     = []
}

variable "certificate_arn" {
  type        = string
  description = "The ACM certificate of 'domain'."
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
    subnet_ids               = list(string)
    load_balancer_subnet_ids = list(string)
  })
  description = "The network to be in: the machines' subnets, which have to lead to the internet, and two of different zones for the load balancer. Without it a VPC is made."
  default     = null
}

variable "instance_type" {
  type        = string
  description = "Each machine: CAD is processor and memory, and one server uses all of it. An x86-64 one."
  default     = "c7i.4xlarge"
}

variable "load_balancer_jwt" {
  type = object({
    issuer        = string
    jwks_endpoint = string
  })
  description = "Have the load balancer verify the bearer token of one RS256 issuer as well, before a server does. A client then has to be told of its identity provider ('pc remote add --issuer --client-id'), since no server can be asked."
  default     = null
}

variable "tags" {
  type        = map(string)
  description = "On everything."
  default     = {}
}
