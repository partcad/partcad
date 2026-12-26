# Specifications 37 to 39, 61, 62 and 70 of docs/design/server.md. Azure and Entra are mocked: nothing is made.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      subscription_id = "00000000-0000-0000-0000-000000000001"
      tenant_id       = "00000000-0000-0000-0000-000000000002"
    }
  }
  mock_data "azurerm_key_vault" {
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.KeyVault/vaults/cad-vault"
      vault_uri = "https://cad-vault.vault.azure.net/"
    }
  }
  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Network/virtualNetworks/cad/subnets/cad"
    }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Network/networkSecurityGroups/cad"
    }
  }
  mock_resource "azurerm_public_ip" {
    defaults = {
      id         = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Network/publicIPAddresses/cad"
      ip_address = "203.0.113.10"
    }
  }
  mock_resource "azurerm_nat_gateway" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Network/natGateways/cad"
    }
  }
  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.ManagedIdentity/userAssignedIdentities/cad"
      principal_id = "00000000-0000-0000-0000-000000000003"
      client_id    = "00000000-0000-0000-0000-000000000008"
    }
  }
  mock_resource "azurerm_orchestrated_virtual_machine_scale_set" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Compute/virtualMachineScaleSets/cad"
    }
  }
  mock_resource "azurerm_application_gateway" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Network/applicationGateways/cad"
      backend_address_pool = {
        id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Network/applicationGateways/cad/backendAddressPools/servers"
      }
    }
  }
}

mock_provider "azapi" {}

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
  name           = "cad"
  location       = "westeurope"
  domain         = "cad.example.com"
  key_vault      = { name = "cad-vault", resource_group_name = "cad" }
  certificate    = "cad-example-com"
  allowed_cidrs  = ["10.0.0.0/8"]
  tokens_secret  = "cad-tokens"
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f nobody"
  cache          = { create = true }
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main", refresh = 300 } },
    { name = "gripper", git = { url = "https://github.com/example/gripper.git" } }
  ]
}

run "there_are_as_many_as_are_needed_and_each_is_the_same" {
  variables {
    instances = { min = 3, max = 12 }
    warmup    = ["robot"]
  }
  assert {
    condition     = one(one(azurerm_monitor_autoscale_setting.this.profile).capacity).minimum == 3 && one(one(azurerm_monitor_autoscale_setting.this.profile).capacity).maximum == 12 && azurerm_orchestrated_virtual_machine_scale_set.this.instances == 3
    error_message = "the group is not between the two"
  }
  assert {
    condition     = { for rule in one(azurerm_monitor_autoscale_setting.this.profile).rule : one(rule.scale_action).direction => "${one(rule.metric_trigger).metric_name} ${one(rule.metric_trigger).threshold}" } == { Increase = "Percentage CPU 60", Decrease = "Percentage CPU 25" }
    error_message = "it does not grow and shrink with the work"
  }
  assert {
    condition     = module.boot.config.workspaces.fixed && alltrue([for one in module.boot.config.workspaces.list : one.readOnly]) && length(module.boot.config.workspaces.list) == 2
    error_message = "one of them could have what the others have not"
  }
  assert {
    condition     = join(" ", module.boot.config.warmup.workspaces) == "robot" && one(azurerm_orchestrated_virtual_machine_scale_set.this.automatic_instance_repair).grace_period == "PT30M"
    error_message = "a new one is sent people it is not ready for, or taken away before it is"
  }
  assert {
    condition     = length(regexall("(?m)^ExecStart=/usr/bin/docker run .*--name partcad-server ", module.boot.script)) == 1
    error_message = "there is not one server on each"
  }
  assert {
    condition     = azurerm_orchestrated_virtual_machine_scale_set.this.upgrade_mode == "Rolling" && one(azurerm_orchestrated_virtual_machine_scale_set.this.rolling_upgrade_policy).maximum_surge_instances_enabled
    error_message = "one goes before there is another"
  }
}

run "a_user_is_kept_where_they_were_and_a_machine_finishes" {
  assert {
    condition     = one(azurerm_application_gateway.this.backend_http_settings).cookie_based_affinity == "Enabled" && one(azurerm_application_gateway.this.backend_http_settings).request_timeout == 86400
    error_message = "a user would be a stranger each time, or a tunnel cut before it has to be"
  }
  assert {
    condition     = one(one(azurerm_application_gateway.this.backend_http_settings).connection_draining).enabled && one(one(azurerm_application_gateway.this.backend_http_settings).connection_draining).drain_timeout_sec == 900 && module.boot.config.limits.maxConnectionAge < 86400
    error_message = "what is being served is cut by the gateway"
  }
  assert {
    condition     = one(azurerm_orchestrated_virtual_machine_scale_set.this.termination_notification).enabled && one(azurerm_orchestrated_virtual_machine_scale_set.this.termination_notification).timeout == "PT15M" && module.boot.config.shutdown.grace == 840
    error_message = "a server is given longer than Azure waits, or is not told at all"
  }
  assert {
    condition     = one(azurerm_application_gateway.this.probe).path == "/readyz" && jsondecode(one(azurerm_orchestrated_virtual_machine_scale_set.this.extension).settings).requestPath == "/readyz"
    error_message = "a machine that is not ready is sent people"
  }
}

run "nobody_reaches_one_but_by_the_gateway" {
  assert {
    condition     = azurerm_network_security_rule.gateway.source_address_prefix == "10.80.1.0/24" && azurerm_network_security_rule.gateway.destination_port_range == "8017" && azurerm_network_security_rule.nobody_else.access == "Deny" && length([for one in one(azurerm_orchestrated_virtual_machine_scale_set.this.network_interface).ip_configuration : one if length(one.public_ip_address) > 0]) == 0
    error_message = "a machine is reached past the gateway"
  }
  assert {
    condition     = azurerm_network_security_rule.into_the_gateway["https"].source_address_prefixes == toset(["10.0.0.0/8"]) && azurerm_network_security_rule.into_the_gateway["others"].access == "Deny"
    error_message = "others reach the gateway"
  }
  assert {
    condition     = one(azurerm_application_gateway.this.http_listener).protocol == "Https" && one(azurerm_application_gateway.this.http_listener).frontend_ip_configuration_name == "private" && output.address == "10.80.1.10"
    error_message = "it listens to the internet, or in the clear"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].trustedProxies) == "10.80.1.0/24"
    error_message = "every client would be one address"
  }
}

run "the_cache_is_every_machine_s" {
  variables {
    cache_readers = ["00000000-0000-0000-0000-000000000009"]
  }
  assert {
    condition     = output.cache_url == module.boot.environment.PC_CACHE_BUCKET && module.cache[0].made.private && length(module.cache[0].granted) == 2
    error_message = "the servers are not told of a cache that is their own"
  }
}

run "entra_says_who_is_calling" {
  variables {
    exposure      = "public"
    auth          = ["entra"]
    tokens_secret = ""
    config_secret = "cad-config"
    entra_roles   = { viewer = ["00000000-0000-0000-0000-00000000000b"] }
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].auth) == "oidc" && length(module.boot.config.auth.oidc) == 1 && one(azurerm_application_gateway.this.http_listener).frontend_ip_configuration_name == "public"
    error_message = "nobody is asked, or nobody reaches it"
  }
  assert {
    condition     = keys(azurerm_role_assignment.secrets) == ["config"] && endswith(azurerm_role_assignment.secrets["config"].scope, "/vaults/cad-vault/secrets/cad-config")
    error_message = "the machines read more than theirs"
  }
}

run "no_machine_makes_a_token" {
  command = plan
  variables {
    tokens_secret = ""
  }
  expect_failures = [azurerm_orchestrated_virtual_machine_scale_set.this]
}

run "what_one_built_the_others_have" {
  command = plan
  variables {
    cache = null
  }
  expect_failures = [azurerm_orchestrated_virtual_machine_scale_set.this]
}

run "azure_waits_no_longer_than_it_does" {
  command = plan
  variables {
    drain_seconds = 1800
  }
  expect_failures = [azurerm_orchestrated_virtual_machine_scale_set.this]
}

run "nobody_makes_one_of_them_another" {
  command = plan
  variables {
    server_config = { workspaces = { list = [{ name = "robot", directory = "/srv/robot" }] } }
  }
  expect_failures = [azurerm_orchestrated_virtual_machine_scale_set.this]
}
