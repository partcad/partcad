variable "name" {
  type        = string
  description = "What everything here is called."
  default     = "partcad"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,24}[a-z0-9]$", var.name))
    error_message = "name is 3 to 26 lower-case letters, digits and dashes, beginning with a letter."
  }
}

variable "partcad_version" {
  type        = string
  description = "The release of PartCAD to run. The default is the one this module came with."
  default     = "0.10.142"
}

variable "server_config" {
  type        = any
  description = "The server's configuration (server/config has examples), merged over what this module decides."
  default     = {}
}

variable "partcad_env" {
  type        = map(string)
  description = "PC_* for the server's own PartCAD: sandboxes, caches, the index. Not for credentials: the cloud and Terraform's state keep this as it is."
  default     = {}

  validation {
    condition     = alltrue([for name in keys(var.partcad_env) : startswith(name, "PC_") && !startswith(name, "PC_SERVER_")])
    error_message = "partcad_env takes PC_* variables; what configures the server itself goes into server_config."
  }
  validation {
    condition     = alltrue([for name in keys(var.partcad_env) : !can(regex("(TOKEN|SECRET|PASSWORD|PASSPHRASE)", name))])
    error_message = "partcad_env is kept as it is by the cloud and in Terraform's state: a credential goes into the server's own PartCAD configuration, or into a secret there that is named."
  }
}

variable "workspaces" {
  type        = any
  description = "The workspaces: a list as 'workspaces.list' of the server's configuration has it."
  default     = []
}

variable "oidc" {
  type        = any
  description = "The issuers whose tokens the server takes ('auth.oidc' of its configuration), where 'auth' has 'oidc'."
  default     = []
}

variable "domain" {
  type        = string
  description = "The name clients know the server by. Needed unless 'exposure' is 'none'."
  default     = ""

  validation {
    # And no address with a scheme or a port, which would be another way to it, in the clear.
    condition     = var.domain == "" || can(regex("^([a-z0-9]([a-z0-9-]*[a-z0-9])?\\.)+[a-z][a-z0-9-]*[a-z0-9]$", var.domain))
    error_message = "domain is a name, such as 'partcad.example.com', without 'https://' and without a port."
  }
}

variable "state_disk_gb" {
  type        = number
  description = "The disk with the sandboxes, the caches, the tokens and the workspaces. It outlives the server."
  default     = 100

  validation {
    condition     = var.state_disk_gb >= 20
    error_message = "A sandbox is two to three gigabytes: 20 GB at least."
  }
}

variable "instance_identity" {
  type        = bool
  description = "Let the server act as an identity of its own in the cloud, for an object-store cache. Every CAD script it runs can then do so too, which is why it is not the default."
  default     = false
}
