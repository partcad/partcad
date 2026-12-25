output "url" {
  description = "Where the server is, for 'pc remote add'. The address 'domain' has to lead to is the Service's, or the Gateway's."
  value       = var.exposure == "none" ? "http://localhost:8017" : "https://${var.domain}"
}

output "tunnel" {
  description = "With exposure = 'none': what makes 'url' lead there."
  value       = var.exposure == "none" ? "kubectl port-forward --namespace ${var.namespace} service/${var.name} 8017:8017" : null
}

output "client_id" {
  description = "With 'entra' in 'auth': the application 'pc remote login' logs in to. The server tells it to whoever asks."
  value       = one(module.entra[*].issuer.clientId)
}

output "principal_id" {
  description = "Who the server is to Azure, with 'instance_identity': for a role on a cache's storage account."
  value       = one(azurerm_user_assigned_identity.this[*].principal_id)
}
