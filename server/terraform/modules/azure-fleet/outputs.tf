output "url" {
  description = "Where the servers are, for 'pc remote add'."
  value       = "https://${var.domain}"
}

output "address" {
  description = "The gateway's address, which 'domain' has to lead to."
  value       = local.public ? azurerm_public_ip.gateway.ip_address : one([for one in azurerm_application_gateway.this.frontend_ip_configuration : one.private_ip_address if one.name == "private"])
}

output "group" {
  description = "The scale set, for 'az vmss list-instances'."
  value       = azurerm_orchestrated_virtual_machine_scale_set.this.name
}

output "client_id" {
  description = "With 'entra' in 'auth': the application 'pc remote login' logs in to. The servers tell it to whoever asks."
  value       = one(module.entra[*].issuer.clientId)
}

output "principal_id" {
  description = "Who the machines are to Azure: for a role on what else they are to use, with 'instance_identity'."
  value       = azurerm_user_assigned_identity.machine.principal_id
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}
