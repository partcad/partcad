# The application a PartCAD server is to an Entra tenant, which 'pc remote login' logs in to. What
# 'azure-vm' and 'azure-aks' share, and not a module to use on its own.

locals {
  # What an application here says of a caller, in the claim 'roles' of a token for it.
  app_roles = {
    administrator = "Administers the server: its workspaces and its tokens."
    editor        = "Changes the workspaces."
    viewer        = "Looks at the workspaces."
  }
}

data "azuread_client_config" "this" {}

resource "azuread_application" "this" {
  display_name     = "PartCAD server ${var.name}"
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.this.object_id]

  # A program on somebody's own machine, which can keep no secret: there is none.
  fallback_public_client_enabled = true
  public_client {
    # With any port, which Entra allows of this name alone.
    redirect_uris = ["http://localhost"]
  }

  api {
    requested_access_token_version = 2
    oauth2_permission_scope {
      id                         = uuidv5("url", "https://partcad.org/server/scope/access")
      value                      = "access"
      type                       = "User"
      admin_consent_display_name = "Use the PartCAD server"
      admin_consent_description  = "Call the PartCAD server ${var.name} as the person who logged in."
      user_consent_display_name  = "Use the PartCAD server"
      user_consent_description   = "Call the PartCAD server ${var.name} as you."
    }
  }

  dynamic "app_role" {
    for_each = local.app_roles
    content {
      id                   = uuidv5("url", "https://partcad.org/server/role/${app_role.key}")
      value                = app_role.key
      display_name         = title(app_role.key)
      description          = app_role.value
      allowed_member_types = ["User"]
    }
  }

  lifecycle {
    # Made beside this, since it has the application's own number in it.
    ignore_changes = [identifier_uris]
  }
}

resource "azuread_application_identifier_uri" "this" {
  application_id = azuread_application.this.id
  identifier_uri = "api://${azuread_application.this.client_id}"
}

resource "azuread_service_principal" "this" {
  client_id = azuread_application.this.client_id
  owners    = [data.azuread_client_config.this.object_id]
  # Nobody has a token for it who was given no role in it.
  app_role_assignment_required = true
}

resource "azuread_app_role_assignment" "this" {
  for_each = {
    for pair in flatten([for role, who in var.entra_roles : [for one in who : { role = role, who = one }]]) :
    "${pair.role}/${pair.who}" => pair
  }
  app_role_id         = uuidv5("url", "https://partcad.org/server/role/${each.value.role}")
  principal_object_id = each.value.who
  resource_object_id  = azuread_service_principal.this.object_id
}
