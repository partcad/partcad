output "url" {
  description = "Where the server is, for 'pc remote add'. The load balancer's own name, which 'domain' has to lead to, is in 'kubectl get ingress'."
  value       = var.exposure == "none" ? "http://localhost:8017" : "https://${var.domain}"
}

output "tunnel" {
  description = "With exposure = 'none': what makes 'url' lead there."
  value       = var.exposure == "none" ? "kubectl port-forward --namespace ${var.namespace} service/${var.name} 8017:8017" : null
}

output "role" {
  description = "Who the server is to AWS, with 'cache' or 'instance_identity': for a policy on what else it is to use."
  value       = one(aws_iam_role.this[*].name)
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}

output "cache_reader_role" {
  description = "The role 'cache_readers' assume to read it: the 'role_arn' of a profile on each one's machine, which 'pc remote use --cache-profile' names."
  value       = one(module.cache[*].reader_role)
}
