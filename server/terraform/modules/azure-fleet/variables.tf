variable "location" {
  type        = string
  description = "The region: 'westeurope'."
}

variable "resource_group_name" {
  type        = string
  description = "The resource group to make everything in. Without it one is made."
  default     = ""
}

variable "zones" {
  type        = list(string)
  description = "The availability zones to spread the machines and the gateway over: ['1', '2', '3'], or none in a region without them."
  default     = []
}

variable "auth" {
  type        = list(string)
  description = "What the servers take as proof of who is calling: 'token', 'oidc', or 'entra', for this tenant's own people, with an application registration made here."
  default     = ["token"]

  validation {
    condition     = length(var.auth) > 0 && alltrue([for name in var.auth : contains(["token", "oidc", "entra"], name)])
    error_message = "auth is a list of 'token', 'oidc' and 'entra'."
  }
}

variable "entra_roles" {
  type        = map(list(string))
  description = "With 'entra' in 'auth': who has each role of the servers ('administrator', 'editor', 'viewer'), by the object ids of users and groups."
  default     = {}
}

variable "exposure" {
  type        = string
  description = "Who can reach the gateway: 'private' (the virtual network it is in) or 'public' (at an address of the internet)."
  default     = "private"

  validation {
    condition     = contains(["private", "public"], var.exposure)
    error_message = "exposure is 'private' or 'public': there is no way to several machines but by their gateway."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach the gateway, on port 443. Needed: nothing else stands in front of it."
  default     = []
}

variable "key_vault" {
  type = object({
    name                = string
    resource_group_name = string
  })
  description = "The key vault, there already and with role-based access, that 'certificate', 'tokens_secret' and 'config_secret' are in by their names."
}

variable "certificate" {
  type        = string
  description = "The certificate of 'domain', by its name in the vault. The gateway takes a renewed one within hours."
}

variable "network" {
  type = object({
    subnet_id         = string
    gateway_subnet_id = string
    gateway_cidr      = string
  })
  description = "The network to be in: the machines' subnet, which has to lead to the internet; and one for the gateway alone, whose rules are made here, with its range. Without it a virtual network is made, with a NAT gateway."
  default     = null
}

variable "vm_size" {
  type        = string
  description = "Each machine: CAD is processor and memory, and one server uses all of it. An x86-64 one."
  default     = "Standard_D8s_v5"
}

variable "ssh_public_key" {
  type        = string
  description = "The key of the machines' administrator, 'partcad'. Azure asks for one; no rule lets anybody use it."
}

variable "tags" {
  type        = map(string)
  description = "On everything."
  default     = {}
}
