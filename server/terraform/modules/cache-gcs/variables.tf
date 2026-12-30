# What the modules of this cloud share, and not one to use on its own: a bucket for a server's
# cache, made or taken as it is, and who may do what with it. docs/design/server.md, section 13.2.

variable "name" {
  type        = string
  description = "What the server is called."
}

variable "cache" {
  type        = any
  description = "The 'cache' of the module, with its defaults."
}

variable "readers" {
  type        = list(string)
  description = "Its 'cache_readers'."

  validation {
    condition     = alltrue([for reader in var.readers : can(regex("^(user|group|serviceAccount|domain|principal|principalSet):.+$", reader))])
    error_message = "cache_readers are 'user:', 'group:', 'serviceAccount:' or 'domain:' and a name: never 'allUsers' or 'allAuthenticatedUsers'."
  }
}

variable "project" {
  type        = string
  description = "The project a bucket is made in."
}

variable "location" {
  type        = string
  description = "Where one is made, where 'cache.location' does not say."
}

variable "server_member" {
  type        = string
  description = "Who the server is: 'serviceAccount:<email>'."
}

variable "labels" {
  type        = map(string)
  description = "On the bucket."
}
