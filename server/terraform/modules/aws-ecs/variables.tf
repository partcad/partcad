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
  description = "Who can reach the server: 'private' (the VPC it is in, by an internal load balancer) or 'public' (an internet-facing one). There is no 'none': the only other way to a task is as the task itself."
  default     = "private"

  validation {
    condition     = contains(["private", "public"], var.exposure)
    error_message = "exposure is 'private' or 'public'."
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
  description = "The network to be in: the subnets of the task and its file system, of different zones, which have to lead to the internet, and two for the load balancer. Without it a VPC is made."
  default     = null
}

variable "token_secret_arn" {
  type        = string
  description = "With 'token' in 'auth': the Secrets Manager secret, there already, with the token file 'pc server token add --file' writes. It has hashes, and the token itself is known to whoever ran that."
  default     = ""
}

variable "cpu" {
  type        = number
  description = "The task's processor, 1024 to one: CAD is processor and memory."
  default     = 4096
}

variable "memory" {
  type        = number
  description = "The task's memory, in MiB, of what Fargate has for 'cpu'."
  default     = 16384
}

variable "ephemeral_storage_gb" {
  type        = number
  description = "The task's own disk, for what is being built: 21 to 200."
  default     = 60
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

variable "replicas" {
  type        = number
  description = "How many servers. More than one is one to whoever uses it, a client kept on theirs: every workspace is then read-only, the list of them is this module's alone, and 'cache' is needed, for what one of them built to be the others'. The state of each is then the task's own, on its ephemeral storage, and not on EFS."
  default     = 1

  validation {
    condition     = var.replicas >= 1 && floor(var.replicas) == var.replicas
    error_message = "replicas is a number of servers, one at least."
  }
}
