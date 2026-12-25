variable "name" {
  type        = string
  description = "What the server is called."
}

variable "tenant_id" {
  type        = string
  description = "The tenant whose people it is for."
}

variable "entra_roles" {
  type        = map(list(string))
  description = "Who has each role of the server, by the object ids of users and groups."

  validation {
    condition     = alltrue([for role in keys(var.entra_roles) : contains(["administrator", "editor", "viewer"], role)])
    error_message = "entra_roles has the roles 'administrator', 'editor' and 'viewer'."
  }
}
