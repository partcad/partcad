output "url" {
  description = "Where the server is, for 'pc remote add'. The load balancer's own name, which 'domain' has to lead to, is in 'kubectl get ingress'."
  value       = var.exposure == "none" ? "http://localhost:8017" : "https://${var.domain}"
}

output "tunnel" {
  description = "With exposure = 'none': what makes 'url' lead there."
  value       = var.exposure == "none" ? "kubectl port-forward --namespace ${var.namespace} service/${var.name} 8017:8017" : null
}

output "role" {
  description = "Who the server is to AWS, with 'instance_identity': for a policy on a cache's bucket."
  value       = one(aws_iam_role.this[*].name)
}
