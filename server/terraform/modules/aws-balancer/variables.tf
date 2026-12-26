variable "name" {
  type        = string
  description = "What everything here is called."
}

variable "public" {
  type        = bool
  description = "Whether it faces the internet, or the network it is in."
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Who may reach it. Empty for everybody, of a public one alone."
}

variable "vpc_id" {
  type        = string
  description = "The network."
}

variable "subnet_ids" {
  type        = list(string)
  description = "Two subnets at least, of different zones."
}

variable "server_security_group_id" {
  type        = string
  description = "The security group of the server, which is let in from here by a rule there."
}

variable "target_type" {
  type        = string
  description = "What is behind it: 'instance' or 'ip'."
}

variable "domain" {
  type        = string
  description = "The name it is reached by."
}

variable "certificate_arn" {
  type        = string
  description = "The ACM certificate of that name."
}

variable "zone_id" {
  type        = string
  description = "The Route 53 zone to make the name in, or ''."
}

variable "load_balancer_jwt" {
  type = object({
    issuer        = string
    jwks_endpoint = string
  })
  description = "The issuer whose tokens it verifies before the server does, or null."
}

variable "sticky" {
  type        = bool
  description = "Whether each client is kept on the server that answered it last, by a cookie: there are several."
  default     = false
}

variable "drain_seconds" {
  type        = number
  description = "How long a server that is taken away still serves what it was serving."
  default     = 90
}

variable "health_path" {
  type        = string
  description = "What is asked of a server to know that it can be sent somebody."
  default     = "/healthz"
}

variable "tags" {
  type        = map(string)
  description = "On everything."
}
