variable "name" {
  type        = string
  description = "What everything here is called."
}

variable "tags" {
  type        = map(string)
  description = "On everything."
}
