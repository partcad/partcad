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

locals {
  own = merge(
    {
      diagnostics = { listen = null }
      workspaces  = { root = "${var.root}/workspaces", list = var.workspaces }
      shutdown    = { grace = 60 }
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
