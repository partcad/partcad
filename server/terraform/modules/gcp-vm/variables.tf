variable "project" {
  type        = string
  description = "The project everything is made in."
}

variable "zone" {
  type        = string
  description = "The zone of the machine and its disk: 'europe-west4-a'."
}

variable "auth" {
  type        = list(string)
  description = "What the server takes as proof of who is calling: 'token', 'oidc', or 'iap' alone, for Google's Identity-Aware Proxy in front of it."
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
  description = "Who can reach the server: 'none' (nobody but by SSH through IAP), 'private' (the network it is in) or 'public' (an external load balancer)."
  default     = "none"

  validation {
    condition     = contains(["none", "private", "public"], var.exposure)
    error_message = "exposure is 'none', 'private' or 'public'."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach it, where anybody may: with 'private' the ranges of the network (needed), with 'public' the addresses let through (empty for all of them)."
  default     = []
}

variable "network" {
  type = object({
    network    = string
    subnetwork = string
  })
  description = "The network to be in, by self links. Without it one is made, with a NAT for the machine to reach the world by."
  default     = null
}

variable "machine_type" {
  type        = string
  description = "The machine: CAD is processor and memory."
  default     = "e2-standard-4"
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
