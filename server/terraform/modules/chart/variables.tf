variable "name" {
  type        = string
  description = "The release, and what everything of it is called."
}

variable "namespace" {
  type        = string
  description = "The namespace."
}

variable "partcad_version" {
  type        = string
  description = "The tag of the image."
}

variable "server_config" {
  type        = any
  description = "What the deployment says of the server's configuration."
}

variable "partcad_env" {
  type        = map(string)
  description = "PC_* for the server's own PartCAD."
}

variable "workspaces" {
  type        = any
  description = "The list of workspaces."
}

variable "auth" {
  type        = list(string)
  description = "What the listener takes, as the server's configuration names it."
}

variable "auth_config" {
  type        = any
  description = "What the module decides of 'auth' of that configuration."
}

variable "oidc" {
  type        = any
  description = "The issuers."
}

variable "roles" {
  type        = any
  description = "What the module decides of 'roles', or {}."
  default     = {}
}

variable "domain" {
  type        = string
  description = "The name clients know the server by."
}

variable "exposure" {
  type        = string
  description = "'none', 'private' or 'public'."
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach it."
}

variable "reached_from" {
  type        = list(string)
  description = "The networks whose packets reach the pod: the load balancer's, or 'allowed_cidrs' where it passes a caller's own address on."
}

variable "trusted_proxies" {
  type        = list(string)
  description = "The networks of what is in front of the server and says who is behind it."
}

variable "token_secret" {
  type = object({
    name = string
    key  = string
  })
  description = "The Secret with the token file, or null."
}

variable "tls_secret" {
  type        = string
  description = "The Secret with the server's own certificate, or ''."
}

variable "state_disk_gb" {
  type        = number
  description = "The volume."
}

variable "storage_class" {
  type        = string
  description = "Its storage class, or '' for the one made here."
}

variable "storage" {
  type = object({
    provisioner = string
    parameters  = map(string)
  })
  description = "What a storage class made here is of."
}

variable "runtime_class_name" {
  type        = string
  description = "The runtime class, or ''."
}

variable "instance_identity" {
  type        = bool
  description = "Whether the pod may ask the cloud who it is."
}

variable "values" {
  type        = any
  description = "What the cloud needs of the chart: 'service', 'ingress', 'httpRoute', 'serviceAccount', 'podLabels'."
}

variable "objects" {
  type        = any
  description = "What the cloud needs beside it."
}

variable "chart_values" {
  type        = any
  description = "What the deployment says of the chart's values, last."
}

variable "replicas" {
  type        = number
  description = "How many servers."
  default     = 1
}

variable "resources" {
  type        = any
  description = "What each is given of its node, or null for what the chart gives."
  default     = null
}

variable "cached" {
  type        = bool
  description = "Whether they are told of a cache."
  default     = false
}
