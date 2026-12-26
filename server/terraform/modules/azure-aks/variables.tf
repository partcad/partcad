variable "resource_group_name" {
  type        = string
  description = "The resource group for what is made of Azure's. The cluster itself is the one the 'helm' provider is configured with."
}

variable "oidc_issuer_url" {
  type        = string
  description = "With 'cache' or 'instance_identity': the cluster's issuer, 'az aks show --query oidcIssuerProfile.issuerUrl'."
  default     = ""
}

variable "auth" {
  type        = list(string)
  description = "What the server takes as proof of who is calling: 'token', 'oidc', or 'entra', for this tenant's own people, with an application registration made here."
  default     = ["token"]

  validation {
    condition     = length(var.auth) > 0 && alltrue([for name in var.auth : contains(["token", "oidc", "entra"], name)])
    error_message = "auth is a list of 'token', 'oidc' and 'entra'."
  }
}

variable "entra_roles" {
  type        = map(list(string))
  description = "With 'entra' in 'auth': who has each role of the server ('administrator', 'editor', 'viewer'), by the object ids of users and groups."
  default     = {}
}

variable "gateway" {
  type = object({
    name                               = string
    namespace                          = optional(string)
    section_name                       = optional(string)
    cidrs                              = list(string)
    application_gateway_for_containers = optional(bool, false)
  })
  description = "With exposure = 'public': a Gateway of the cluster's to be behind, which ends the TLS, and the networks it comes from ('cidrs': of Application Gateway for Containers, its subnet). Without it the server has a load balancer of its own, and serves 'tls_secret' itself."
  default     = null
}

variable "tags" {
  type        = map(string)
  description = "On everything of Azure's."
  default     = {}
}
