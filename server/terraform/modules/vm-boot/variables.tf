# Not a module to use on its own: what the VM modules share. It makes no resource.

variable "partcad_version" {
  type        = string
  description = "The release to run: the tag of the image."
}

variable "image" {
  type        = string
  description = "The image, without its tag."
  default     = "ghcr.io/partcad/partcad"
}

variable "config" {
  type        = any
  description = "What the module decides of the server's configuration."
}

variable "server_config" {
  type        = any
  description = "What the deployment says of it: merged over the module's, a section into a section."
}

variable "workspaces" {
  type        = any
  description = "The list of workspaces."
}

variable "partcad_env" {
  type        = map(string)
  description = "PC_* for the server's own PartCAD."
}

variable "bind" {
  type        = string
  description = "The address of the machine the server is at."
}

variable "caddy" {
  type        = string
  description = "How Caddy, on the machine, has its certificate: 'acme' (a public authority's), 'internal' (one of its own), or '' for no Caddy."
  default     = ""

  validation {
    condition     = contains(["", "acme", "internal"], var.caddy)
    error_message = "caddy is 'acme', 'internal' or ''."
  }
}

variable "domain" {
  type        = string
  description = "The name Caddy serves."
  default     = ""
}

variable "state_device" {
  type        = string
  description = "A shell expression that is the device of the state's disk."
}

variable "publish_token" {
  type        = string
  description = "Shell that puts the token on its standard input into the cloud's secret store; '' where the server takes no token."
  default     = ""
}

variable "prepare" {
  type        = string
  description = "Shell run before the server starts, with the configuration at $CONFIG."
  default     = ""
}

variable "instance_identity" {
  type        = bool
  description = "Whether what runs in a container may act as the machine: a CAD script is such a thing."
}

variable "server_identity" {
  type        = bool
  description = "Whether the server's own container may act as the machine, for the cache, and no other: it is then on the machine's network, and listens at 'bind' itself."
  default     = false
}

variable "fleet" {
  type = object({
    fetch_tokens = string
    fetch_config = string
    ready        = string
    leaving      = string
    left         = string
  })
  description = "For a machine that is one of several, each a piece of shell: what prints the file of tokens and the configuration of the server's own PartCAD out of the cloud's secret store ('' for neither), what tells the group that the server is ready, what succeeds once the machine has been told to go, and what tells the group that the server has stopped. Null for a machine of its own."
  default     = null
}

variable "log_options" {
  type        = string
  description = "Where Docker sends what the server's container writes, as options of 'docker run'; '' for the machine's journal."
  default     = ""
}

variable "runs_once" {
  type        = bool
  description = "Whether the cloud runs the script at the machine's first start alone (cloud-init), so that it has to see to the others itself."
}
