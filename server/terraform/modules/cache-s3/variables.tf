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
    condition     = alltrue([for reader in var.readers : can(regex("^arn:aws[a-z-]*:iam::[0-9]{12}:(root|user/.+|role/.+)$", reader))])
    error_message = "cache_readers are ARNs of roles, of users, or of an account ('arn:aws:iam::123456789012:root'): never everybody."
  }
}

variable "server_role" {
  type        = string
  description = "The name of the role the server is."
}

variable "tags" {
  type        = map(string)
  description = "On everything."
}
