# Specifications 37 to 39 of docs/design/server.md. Azure and Entra are mocked: nothing is made.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      subscription_id = "00000000-0000-0000-0000-000000000001"
      tenant_id       = "00000000-0000-0000-0000-000000000002"
    }
  }
  mock_resource "azurerm_subnet" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Network/virtualNetworks/partcad/subnets/partcad"
    }
  }
  mock_resource "azurerm_network_interface" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Network/networkInterfaces/partcad"
    }
  }
  mock_resource "azurerm_network_security_group" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Network/networkSecurityGroups/partcad"
    }
  }
  mock_resource "azurerm_public_ip" {
    defaults = {
      id         = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Network/publicIPAddresses/partcad"
      ip_address = "203.0.113.10"
    }
  }
  mock_resource "azurerm_nat_gateway" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Network/natGateways/partcad"
    }
  }
  mock_resource "azurerm_managed_disk" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Compute/disks/partcad-state"
    }
  }
  mock_resource "azurerm_linux_virtual_machine" {
    defaults = {
      id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Compute/virtualMachines/partcad"
      identity = {
        principal_id = "00000000-0000-0000-0000-000000000003"
        tenant_id    = "00000000-0000-0000-0000-000000000002"
      }
    }
  }
  mock_resource "azurerm_key_vault" {
    defaults = {
      id        = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.KeyVault/vaults/partcad-1"
      vault_uri = "https://partcad-1.vault.azure.net/"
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

override_resource {
  target = azurerm_subnet.bastion
  values = {
    id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/partcad/providers/Microsoft.Network/virtualNetworks/partcad/subnets/AzureBastionSubnet"
  }
}

variables {
  location = "westeurope"
  # Nobody's: 32 bytes counted up from nought.
  ssh_public_key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAABAgMEBQYHCAkKCwwNDg8QERITFBUWFxgZGhscHR4f nobody"
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main" } }
  ]
}

run "nobody_reaches_it_but_by_bastion" {
  assert {
    condition     = length(azurerm_network_security_rule.https) + length(azurerm_network_security_rule.certificate) + length(azurerm_public_ip.this) == 0
    error_message = "there is another way in"
  }
  assert {
    condition     = azurerm_network_security_rule.ssh[0].destination_port_range == "22" && azurerm_network_security_rule.ssh[0].source_address_prefix == one(azurerm_subnet.bastion[0].address_prefixes)
    error_message = "SSH is for the Bastion alone"
  }
  assert {
    condition     = azurerm_network_security_rule.nobody_else.access == "Deny" && azurerm_network_security_rule.nobody_else.source_address_prefix == "*"
    error_message = "the rest of the virtual network is let in, which is what Azure does unasked"
  }
  assert {
    condition     = strcontains(module.boot.script, "--publish 127.0.0.1:8017:8017") && !strcontains(module.boot.script, "partcad-caddy")
    error_message = "the port is not published on the machine's loopback alone"
  }
  assert {
    condition     = length(module.entra) == 0
    error_message = "there is an application nobody asked for"
  }
}

run "the_network_it_is_in_reaches_it" {
  variables {
    exposure      = "private"
    domain        = "partcad.corp.example.com"
    allowed_cidrs = ["10.0.0.0/8"]
    network = {
      subnet_id = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/corp/providers/Microsoft.Network/virtualNetworks/corp/subnets/cad"
    }
  }
  assert {
    condition     = azurerm_network_security_rule.https[0].source_address_prefixes == toset(["10.0.0.0/8"]) && azurerm_network_security_rule.https[0].destination_port_range == "443"
    error_message = "it is reached by others, or not by TLS"
  }
  assert {
    condition     = length(azurerm_virtual_network.this) + length(azurerm_public_ip.this) + length(azurerm_bastion_host.this) + length(azurerm_network_security_rule.ssh) == 0
    error_message = "it is not in the network that was named, or there is another way in"
  }
  assert {
    condition     = strcontains(module.boot.script, "partcad-caddy")
    error_message = "nothing serves TLS"
  }
}

run "the_addresses_that_are_let_through" {
  variables {
    exposure      = "public"
    domain        = "partcad.example.com"
    allowed_cidrs = ["198.51.100.0/24"]
  }
  assert {
    condition     = azurerm_network_security_rule.https[0].source_address_prefixes == toset(["198.51.100.0/24"])
    error_message = "everybody is let through"
  }
  assert {
    condition     = azurerm_public_ip.this[0].idle_timeout_in_minutes == 30
    error_message = "a tunnel would be cut before it has to be"
  }
  assert {
    condition     = azurerm_network_security_rule.certificate[0].destination_port_range == "80"
    error_message = "a certificate cannot be had"
  }
  assert {
    condition     = strcontains(module.boot.script, "--publish 127.0.0.1:8017:8017") && join(" ", module.boot.config.listen[0].trustedProxies) == "172.17.0.1/32"
    error_message = "the server is reached past Caddy, or every client would be one address"
  }
}

run "entra_says_who_is_calling" {
  variables {
    exposure      = "public"
    domain        = "partcad.example.com"
    allowed_cidrs = ["198.51.100.0/24"]
    auth          = ["entra", "token"]
    entra_roles   = { editor = ["00000000-0000-0000-0000-00000000000a"] }
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].auth) == "oidc token" && module.boot.config.auth.oidc[0].issuer == "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000002/v2.0"
    error_message = "the server takes a token of another tenant's, or none"
  }
  assert {
    condition     = contains(module.boot.config.auth.oidc[0].audiences, output.client_id)
    error_message = "the server takes a token for something else"
  }
  assert {
    condition     = contains(module.boot.config.roles.administrator, "token:default")
    error_message = "the first token is nobody's"
  }
}

run "who_may_reach_it_is_asked_for" {
  command = plan
  variables {
    exposure = "public"
    domain   = "partcad.example.com"
  }
  expect_failures = [azurerm_linux_virtual_machine.this]
}

run "no_credential_goes_into_the_state" {
  command = plan
  variables {
    partcad_env = { PC_REMOTE_SANDBOX_TOKEN = "x" }
  }
  expect_failures = [var.partcad_env]
}

run "the_cache_is_the_server_s_and_no_script_s" {
  variables {
    cache         = { create = true }
    cache_readers = ["00000000-0000-0000-0000-000000000009"]
  }
  assert {
    condition     = output.cache_url == module.boot.environment.PC_CACHE_BUCKET && module.cache[0].made.private && length(module.cache[0].granted) == 2
    error_message = "the server is not told of a cache that is its own"
  }
  assert {
    condition     = strcontains(module.boot.script, " --network host ") && !strcontains(module.boot.script, "--publish") && module.boot.config.listen[0].address == "127.0.0.1:8017"
    error_message = "the server is not somebody, or is reached past the machine's loopback"
  }
  assert {
    condition     = strcontains(module.boot.script, "ExecStartPre=/usr/local/sbin/partcad-no-identity")
    error_message = "a CAD script can be the machine"
  }
}

run "caddy_is_believed_beside_a_server_with_a_cache" {
  variables {
    exposure      = "private"
    domain        = "partcad.corp.example.com"
    allowed_cidrs = ["10.0.0.0/8"]
    cache         = { bucket = "acmecad/cache", prefix = "cad/" }
  }
  assert {
    condition     = module.boot.config.listen[0].trustedProxies == ["127.0.0.1/32"] && module.boot.config.listen[0].address == "127.0.0.1:8017"
    error_message = "every client would be one address, or the server is reached past Caddy"
  }
  assert {
    condition     = module.cache[0].made == null && strcontains(output.cache_url, "/cad/")
    error_message = "it is another cache"
  }
}
