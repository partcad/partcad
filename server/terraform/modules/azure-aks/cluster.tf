# What every module that installs the chart into a cluster takes: the same file in each.

variable "namespace" {
  type        = string
  description = "The namespace to install into, which is made where it is not there."
  default     = "partcad"
}

variable "exposure" {
  type        = string
  description = "Who can reach the server: 'none' (the cluster it is in, and 'kubectl port-forward'), 'private' (the network the cluster is in) or 'public'."
  default     = "none"

  validation {
    condition     = contains(["none", "private", "public"], var.exposure)
    error_message = "exposure is 'none', 'private' or 'public'."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach it, where anybody may: needed with 'private'."
  default     = []
}

variable "token_secret" {
  type = object({
    name = string
    key  = optional(string, "tokens")
  })
  description = "With 'token' in 'auth': the Secret, of 'namespace' and there already, with the token file 'pc server token add --file' writes. It has hashes, and the token itself is known to whoever ran that."
  default     = null
}

variable "tls_secret" {
  type        = string
  description = "The Secret, of 'namespace' and there already, with the certificate of 'domain' the server itself serves ('tls.crt', 'tls.key', as cert-manager writes them), where nothing in front of it does."
  default     = ""
}

variable "storage_class" {
  type        = string
  description = "The storage class of the state's volume. Without it one is made, whose volumes are kept when the server is removed. A block device: git and conda both misbehave on NFS."
  default     = ""
}

variable "runtime_class_name" {
  type        = string
  description = "What keeps the pod, and the CAD scripts in it, from the node: 'gvisor' on GKE, 'kata-vm-isolation' on AKS."
  default     = ""
}

variable "chart_values" {
  type        = any
  description = "Any other values of the chart 'server/helm/partcad-server', over what this module decides."
  default     = {}
}

variable "replicas" {
  type        = number
  description = "How many servers. More than one is one to whoever uses it, each on a node of its own and a client kept on theirs: every workspace is then read-only, the list of them is this module's alone, and 'cache' is needed, for what one of them built to be the others'."
  default     = 1

  validation {
    condition     = var.replicas >= 1 && floor(var.replicas) == var.replicas
    error_message = "replicas is a number of servers, one at least."
  }
}

variable "resources" {
  type = object({
    requests = optional(map(string), { cpu = "1", memory = "4Gi" })
    limits   = optional(map(string), {})
  })
  description = "What each server is given of its node, as a container's 'resources'. With a limit of 'cpu' it starts no more than fit in that; without one it counts the cores of the node."
  default     = {}
}
