# The server's configuration, whole: what a module decides of it, and what the deployment says
# over that. Shared by the modules, and not one to use on its own. It makes no resource.

terraform {
  required_version = ">= 1.7.0"
}

variable "root" {
  type        = string
  description = "The directory the state and the workspaces are in."
}

variable "config" {
  type        = any
  description = "What the module decides."
}

variable "server_config" {
  type        = any
  description = "What the deployment says: merged over the module's, a section into a section."
}

variable "workspaces" {
  type        = any
  description = "The list of workspaces."
}

variable "fleet" {
  type        = bool
  description = "Whether this is the configuration of several servers at once: the list of workspaces is then nobody's to change, and no workspace is anybody's to write into."
  default     = false
}

locals {
  own = merge(
    {
      diagnostics = { listen = null }
      workspaces = merge(
        { root = "${var.root}/workspaces", list = [for one in var.workspaces : merge(one, { for key, value in { readOnly = true } : key => value if var.fleet })] },
        { for key, value in { fixed = true } : key => value if var.fleet },
      )
      shutdown = { grace = 60 }
    },
    var.config,
  )

  # A section over a section, and anything else as it is said.
  config = merge(
    local.own,
    var.server_config,
    {
      for key, value in local.own : key => merge(value, var.server_config[key])
      if contains(keys(var.server_config), key) && can(merge(value, var.server_config[key]))
    },
  )
}

output "config" {
  description = "The configuration."
  value       = local.config
}
