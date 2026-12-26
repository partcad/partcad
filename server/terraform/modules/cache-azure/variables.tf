# What the modules of this cloud share, and not one to use on its own: a bucket for a server's
# cache, made or taken as it is, and who may do what with it. docs/design/server.md, section 13.2.

variable "name" {
  type        = string
  description = "What the server is called."
}

variable "cache" {
  type        = any
  description = "The 'cache' of the module, with its defaults."

  validation {
    condition     = var.cache.create || can(regex("^[a-z0-9]{3,24}/[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$", var.cache.bucket))
    error_message = "cache.bucket is '<storage account>/<container>'."
  }
}

variable "readers" {
  type        = list(string)
  description = "Its 'cache_readers'."

  validation {
    condition     = alltrue([for reader in var.readers : can(regex("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$", reader))])
    error_message = "cache_readers are the object ids of users, groups and applications of the tenant."
  }
}

variable "resource_group_name" {
  type        = string
  description = "The group one is made in, and an account that is there is in, where 'cache.resource_group' does not say."
}

variable "location" {
  type        = string
  description = "Where one is made, where 'cache.location' does not say."
}

variable "server_principal_id" {
  type        = string
  description = "Who the server is: the object id of its identity."
}

variable "tags" {
  type        = map(string)
  description = "On the account."
}
