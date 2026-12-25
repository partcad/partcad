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
  description = "PC_* for the server's own PartCAD: sandboxes, caches, the index. Not for credentials: this is written into the machine's metadata and into Terraform's state."
  default     = {}

  validation {
    condition     = alltrue([for name in keys(var.partcad_env) : startswith(name, "PC_") && !startswith(name, "PC_SERVER_")])
    error_message = "partcad_env takes PC_* variables; what configures the server itself goes into server_config."
  }
  validation {
    # It ends up in the machine's metadata and in Terraform's state.
    condition     = alltrue([for name in keys(var.partcad_env) : !can(regex("(TOKEN|SECRET|PASSWORD|PASSPHRASE)", name))])
    error_message = "partcad_env is written into the machine's metadata and into Terraform's state: a credential goes into the server's own configuration on the machine."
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
}

variable "state_disk_gb" {
  type        = number
  description = "The disk with the sandboxes, the caches, the tokens and the workspaces. It outlives the machine."
  default     = 100

  validation {
    condition     = var.state_disk_gb >= 20
    error_message = "A sandbox is two to three gigabytes, and Docker's images are on this disk too: 20 GB at least."
  }
}

variable "instance_identity" {
  type        = bool
  description = "Let the server act as the machine's own identity, for an object-store cache. Every CAD script it runs can then do so too, which is why it is not the default."
  default     = false
}
