output "url" {
  description = "Where the server is, for 'pc remote add'."
  value       = var.exposure == "none" ? "http://localhost:8017" : "https://${var.domain}"
}

output "address" {
  description = "What 'domain' has to lead to, with exposure = 'public'. With 'private' it is the address of the Service."
  value       = local.public ? google_compute_global_address.this[0].address : null
}

output "tunnel" {
  description = "With exposure = 'none': what makes 'url' lead there."
  value       = var.exposure == "none" ? "kubectl port-forward --namespace ${var.namespace} service/${var.name} 8017:8017" : null
}

output "backend_service" {
  description = "With auth = ['iap']: what says the names of the backend services GKE made. The server's is for 'iap.backend_service'."
  value       = local.iap ? "kubectl get gateway ${var.name} --namespace ${var.namespace} -o jsonpath='{.metadata.annotations.networking\\.gke\\.io/backend-services}'" : null
}

output "service_account" {
  description = "Who the server is to Google Cloud, with 'cache' or 'instance_identity': for a role on what else it is to use."
  value       = one(google_service_account.this[*].email)
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}
