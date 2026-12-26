# What every module of several machines takes: the same file in each.

variable "instances" {
  type = object({
    min = optional(number, 2)
    max = optional(number, 8)
  })
  description = "The least and the most machines there are. Between the two their processors decide: more once those are busy on average, fewer once they are not."
  default     = {}

  validation {
    condition     = var.instances.min >= 1 && var.instances.max >= var.instances.min
    error_message = "instances is { min, max }, one at least, and no more at the least than at the most."
  }
}

variable "warmup" {
  type        = list(string)
  description = "The workspaces a new machine makes ready before it is sent anybody, by name: cloned, loaded, their sandboxes built."
  default     = []
}

variable "warmup_timeout" {
  type        = number
  description = "How many seconds it has for that. After them it is sent people all the same."
  default     = 900

  validation {
    condition     = var.warmup_timeout >= 60 && var.warmup_timeout <= 5400
    error_message = "warmup_timeout is 60 to 5400 seconds."
  }
}

variable "drain_seconds" {
  type        = number
  description = "How many seconds a machine that is to go has to finish what it is serving. A request that takes longer is cut."
  default     = 900

  validation {
    condition     = var.drain_seconds >= 60 && var.drain_seconds <= 3600
    error_message = "drain_seconds is 60 to 3600: an hour is the most a load balancer waits."
  }
}

variable "tokens_secret" {
  type        = string
  description = "With 'token' in 'auth': the secret with the file of tokens, there already, by its name in the cloud's secret store. 'pc server token add --file' writes that file. Each machine looks at it every five minutes."
  default     = ""
}

variable "config_secret" {
  type        = string
  description = "The secret with a 'config.yaml' for the PartCAD of every machine, there already: 'git.auth' for private repositories, a store's credential. Each machine looks at it every five minutes, and its server takes a new one as it next starts."
  default     = ""
}
