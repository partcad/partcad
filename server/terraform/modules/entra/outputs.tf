output "issuer" {
  description = "The tenant and this application, as an entry of 'auth.oidc' of the server's configuration."
  value = {
    alias     = "entra"
    issuer    = "https://login.microsoftonline.com/${var.tenant_id}/v2.0"
    audiences = [azuread_application.this.client_id, "api://${azuread_application.this.client_id}"]
    clientId  = azuread_application.this.client_id
    scopes    = ["openid", "offline_access", "api://${azuread_application.this.client_id}/access"]
    claims    = { principal = "oid", name = "preferred_username", groups = "roles" }
  }
}

output "roles" {
  description = "Its roles, as 'roles' of the server's configuration."
  value       = { for role in keys(local.app_roles) : role => ["group:${role}"] }
}
