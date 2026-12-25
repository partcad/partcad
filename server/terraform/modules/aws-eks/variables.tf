variable "cluster_name" {
  type        = string
  description = "The cluster, which has the AWS Load Balancer Controller unless 'exposure' is 'none'. It is the one the 'helm' provider is configured with."
}

variable "auth" {
  type        = list(string)
  description = "What the server takes as proof of who is calling: 'token', 'oidc'."
  default     = ["token"]

  validation {
    condition     = length(var.auth) > 0 && alltrue([for name in var.auth : contains(["token", "oidc"], name)])
    error_message = "auth is a list of 'token' and 'oidc'."
  }
}

variable "certificate_arn" {
  type        = string
  description = "The ACM certificate of 'domain'. Needed unless 'exposure' is 'none'."
  default     = ""
}

variable "load_balancer_subnet_ids" {
  type        = list(string)
  description = "The subnets of the load balancer, two at least and of different zones: public ones with exposure = 'public'. Needed unless 'exposure' is 'none'."
  default     = []
}

variable "ingress_class" {
  type        = string
  description = "The class of the AWS Load Balancer Controller."
  default     = "alb"
}

variable "storage_provisioner" {
  type        = string
  description = "The CSI driver of the storage class made here: the EBS add-on's, or 'ebs.csi.eks.amazonaws.com' in EKS Auto Mode."
  default     = "ebs.csi.aws.com"
}

variable "tags" {
  type        = map(string)
  description = "On everything of AWS's."
  default     = {}
}
