variable "location" {
  type        = string
  description = "The region: 'westeurope'."
}

variable "resource_group_name" {
  type        = string
  description = "The resource group to make everything in. Without it one is made."
  default     = ""
}

variable "zone" {
  type        = string
  description = "The availability zone of the machine and its disk: '1', or null in a region without them."
  default     = null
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

  validation {
    condition     = alltrue([for role in keys(var.entra_roles) : contains(["administrator", "editor", "viewer"], role)])
    error_message = "entra_roles has the roles 'administrator', 'editor' and 'viewer'."
  }
}

variable "exposure" {
  type        = string
  description = "Who can reach the server: 'none' (nobody but by SSH through Bastion), 'private' (the virtual network it is in) or 'public' (the machine has an address)."
  default     = "none"

  validation {
    condition     = contains(["none", "private", "public"], var.exposure)
    error_message = "exposure is 'none', 'private' or 'public'."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach it by HTTPS. Needed unless 'exposure' is 'none': nothing else stands in front of this machine."
  default     = []
}

variable "network" {
  type = object({
    subnet_id    = string
    bastion_cidr = optional(string, "")
  })
  description = "The subnet to be in, which has to lead to the internet, and the range of the Bastion in front of it. Without it a virtual network is made, with a NAT gateway where the machine has no address."
  default     = null
}

variable "bastion" {
  type        = bool
  description = "Make a Bastion in the virtual network made here, to reach the machine by SSH. It is billed by the hour."
  default     = true
}

variable "vm_size" {
  type        = string
  description = "The machine: CAD is processor and memory. An x86-64 one."
  default     = "Standard_D4s_v5"
}

variable "ssh_public_key" {
  type        = string
  description = "The key of the machine's own administrator, 'partcad'. Azure asks for one; 'ssh_users' log in as themselves."
}

variable "ssh_users" {
  type        = list(string)
  description = "The object ids of users and groups who may log in to the machine with their Entra identity."
  default     = []
}

variable "token_readers" {
  type        = list(string)
  description = "The object ids of users and groups who may read the server's first token from the vault."
  default     = []
}

variable "tags" {
  type        = map(string)
  description = "On everything."
  default     = {}
}
