variable "project" {
  type        = string
  description = "The project everything is made in."
}

variable "region" {
  type        = string
  description = "The region of the machines, which are spread over its zones: 'europe-west4'."
}

variable "auth" {
  type        = list(string)
  description = "What the servers take as proof of who is calling: 'token', 'oidc', or 'iap' alone, for Google's Identity-Aware Proxy in front of them."
  default     = ["token"]

  validation {
    condition = (
      length(var.auth) > 0 &&
      alltrue([for name in var.auth : contains(["token", "oidc", "iap"], name)]) &&
      (!contains(var.auth, "iap") || length(var.auth) == 1)
    )
    error_message = "auth is a list of 'token' and 'oidc', or ['iap'] alone."
  }
}

variable "exposure" {
  type        = string
  description = "Who can reach the load balancer: 'private' (the network it is in, by an internal one) or 'public' (an external one, with a certificate Google makes)."
  default     = "private"

  validation {
    condition     = contains(["private", "public"], var.exposure)
    error_message = "exposure is 'private' or 'public': there is no way to several machines but by their load balancer."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach the load balancer: with 'private' the ranges of the network (needed), with 'public' the addresses let through (empty for all of them)."
  default     = []
}

variable "certificate" {
  type        = string
  description = "With 'private': the certificate of 'domain', there already, by its id: a regional one of Certificate Manager's, or a regional SSL certificate."
  default     = ""
}

variable "network" {
  type = object({
    network    = string
    subnetwork = string
    proxy_cidr = optional(string, "")
  })
  description = "The network to be in, by self links; and with 'private' the range of its proxy-only subnet in the region, which an internal load balancer comes from. Without it one is made, with a NAT for the machines to reach the world by."
  default     = null
}

variable "machine_type" {
  type        = string
  description = "Each machine: CAD is processor and memory, and one server uses all of it."
  default     = "c3-standard-8"
}

variable "iap" {
  type = object({
    members              = list(string)
    programmatic_clients = list(string)
  })
  description = "With auth = ['iap']: who IAP lets through ('group:cad@example.com'), and the client ids of the desktop clients 'pc remote login' logs in as."
  default     = null
}

variable "labels" {
  type        = map(string)
  description = "On everything that takes them."
  default     = {}
}
