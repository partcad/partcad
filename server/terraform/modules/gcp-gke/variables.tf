variable "project" {
  type        = string
  description = "The project of the cluster. The cluster itself is the one the 'helm' provider is configured with."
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

variable "iap" {
  type = object({
    members              = list(string)
    programmatic_clients = list(string)
    backend_service      = optional(string, "")
  })
  description = "With auth = ['iap']: who IAP lets through ('group:cad@example.com'), the client ids of the desktop clients 'pc remote login' logs in as, and the backend service GKE made, whose name the output 'backend_service' says how to find once it is there. Until it is named here nobody is let through."
  default     = null
}

variable "labels" {
  type        = map(string)
  description = "On everything of Google Cloud's that takes them."
  default     = {}
}

variable "autopilot" {
  type        = bool
  description = "The cluster is an Autopilot one. Where the server is somebody to Google Cloud ('cache', 'instance_identity'), it is kept to nodes with Workload Identity, on which it cannot be the node; Autopilot has no others, and takes no such rule."
  default     = false
}
