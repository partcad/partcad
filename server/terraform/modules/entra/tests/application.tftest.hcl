# Entra is mocked: nothing is made.

mock_provider "azuread" {
  mock_data "azuread_client_config" {
    defaults = {
      object_id = "00000000-0000-0000-0000-000000000004"
    }
  }
  mock_resource "azuread_application" {
    defaults = {
      id        = "/applications/00000000-0000-0000-0000-000000000005"
      client_id = "00000000-0000-0000-0000-000000000006"
    }
  }
  mock_resource "azuread_service_principal" {
    defaults = {
      object_id = "00000000-0000-0000-0000-000000000007"
    }
  }
}

variables {
  name        = "partcad"
  tenant_id   = "00000000-0000-0000-0000-000000000002"
  entra_roles = { editor = ["00000000-0000-0000-0000-00000000000a"] }
}

run "only_who_was_given_a_role_logs_in" {
  assert {
    condition     = azuread_application.this.sign_in_audience == "AzureADMyOrg" && azuread_service_principal.this.app_role_assignment_required
    error_message = "anybody has a token for the server"
  }
  assert {
    condition     = length(azuread_application.this.password) == 0
    error_message = "there is a secret, which would be in the state"
  }
  assert {
    condition     = join(" ", keys(azuread_app_role_assignment.this)) == "editor/00000000-0000-0000-0000-00000000000a" && contains([for role in azuread_application.this.app_role : role.id if role.value == "editor"], one(values(azuread_app_role_assignment.this)).app_role_id)
    error_message = "somebody has a role that was not given"
  }
  assert {
    condition     = alltrue([for role in azuread_application.this.app_role : contains(output.roles[role.value], "group:${role.value}")])
    error_message = "a role of the application's is none of the server's"
  }
}

run "a_role_there_is_not" {
  command = plan
  variables {
    entra_roles = { owner = [] }
  }
  expect_failures = [var.entra_roles]
}
