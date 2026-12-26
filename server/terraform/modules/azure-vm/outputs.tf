output "url" {
  description = "Where the server is, for 'pc remote add'."
  value       = var.exposure == "none" ? "http://localhost:8017" : "https://${var.domain}"
}

output "address" {
  description = "What 'domain' has to lead to."
  value       = local.public ? azurerm_public_ip.this[0].ip_address : azurerm_network_interface.this.private_ip_address
}

output "token_secret" {
  description = "The vault the server's first token is in, as 'partcad-token': read it with 'az keyvault secret show --name partcad-token --vault-name', as one of 'token_readers'."
  value       = try(azurerm_key_vault.this[0].name, null)
}

output "tunnel" {
  description = "With exposure = 'none': what makes 'url' lead there, as one of 'ssh_users'."
  value = var.exposure != "none" || length(azurerm_bastion_host.this) == 0 ? null : join(" ", [
    "az network bastion ssh --resource-group", local.group, "--name", azurerm_bastion_host.this[0].name,
    "--target-resource-id", azurerm_linux_virtual_machine.this.id, "--auth-type AAD -- -N -L 8017:localhost:8017",
  ])
}

output "client_id" {
  description = "With 'entra' in 'auth': the application 'pc remote login' logs in to. The server tells it to whoever asks."
  value       = one(module.entra[*].issuer.clientId)
}

output "principal_id" {
  description = "Who the server's machine is to Azure: for a role on what else it is to use, with 'instance_identity'."
  value       = azurerm_linux_virtual_machine.this.identity[0].principal_id
}

output "certificate_authority" {
  description = "With exposure = 'private': the file on the machine with the certificate of the authority that signed the server's, for 'pc remote add --ca-file'."
  value       = var.exposure == "private" ? "/var/lib/partcad/caddy/caddy/pki/authorities/local/root.crt" : null
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}
