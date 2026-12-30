# The network, where there is none to be in, and the Application Gateway: it ends TLS, keeps a user on
# their machine by a cookie, and verifies nobody, which each server does.

resource "azurerm_virtual_network" "this" {
  count               = local.made ? 1 : 0
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  address_space       = ["10.80.0.0/16"]
  tags                = var.tags
}

resource "azurerm_subnet" "this" {
  count                = local.made ? 1 : 0
  name                 = var.name
  resource_group_name  = local.group
  virtual_network_name = azurerm_virtual_network.this[0].name
  address_prefixes     = ["10.80.0.0/24"]
  # The way out is one that is written down here.
  default_outbound_access_enabled = false
}

resource "azurerm_subnet" "gateway" {
  count                = local.made ? 1 : 0
  name                 = "${var.name}-gateway"
  resource_group_name  = local.group
  virtual_network_name = azurerm_virtual_network.this[0].name
  address_prefixes     = [local.gateway_cidr]
}

resource "azurerm_public_ip" "outbound" {
  count               = local.made ? 1 : 0
  name                = "${var.name}-outbound"
  resource_group_name = local.group
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = var.tags
}

resource "azurerm_nat_gateway" "this" {
  count               = local.made ? 1 : 0
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  sku_name            = "Standard"
  tags                = var.tags
}

resource "azurerm_nat_gateway_public_ip_association" "this" {
  count                = local.made ? 1 : 0
  nat_gateway_id       = azurerm_nat_gateway.this[0].id
  public_ip_address_id = azurerm_public_ip.outbound[0].id
}

resource "azurerm_subnet_nat_gateway_association" "this" {
  count          = local.made ? 1 : 0
  subnet_id      = azurerm_subnet.this[0].id
  nat_gateway_id = azurerm_nat_gateway.this[0].id
}

# ---- who reaches a machine

resource "azurerm_network_security_group" "machine" {
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  tags                = var.tags
}

resource "azurerm_network_security_rule" "gateway" {
  name                        = "their-gateway"
  resource_group_name         = local.group
  network_security_group_name = azurerm_network_security_group.machine.name
  priority                    = 100
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = local.gateway_cidr
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "8017"
}

# Azure lets a whole virtual network in, and what is peered with it, unless it is told not to.
resource "azurerm_network_security_rule" "nobody_else" {
  name                        = "nobody-else"
  resource_group_name         = local.group
  network_security_group_name = azurerm_network_security_group.machine.name
  priority                    = 4096
  direction                   = "Inbound"
  access                      = "Deny"
  protocol                    = "*"
  source_address_prefix       = "*"
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "*"
}

# ---- who reaches the gateway

resource "azurerm_network_security_group" "gateway" {
  name                = "${var.name}-gateway"
  resource_group_name = local.group
  location            = var.location
  tags                = var.tags
}

locals {
  into_the_gateway = {
    https = { priority = 100, access = "Allow", protocol = "Tcp", port = "443", from = null, ranges = var.allowed_cidrs }
    # Azure's own, by which it runs a gateway. Without them it is not made.
    azure    = { priority = 110, access = "Allow", protocol = "Tcp", port = "65200-65535", from = "GatewayManager", ranges = null }
    balancer = { priority = 120, access = "Allow", protocol = "*", port = "*", from = "AzureLoadBalancer", ranges = null }
    others   = { priority = 4096, access = "Deny", protocol = "*", port = "*", from = "*", ranges = null }
  }
}

resource "azurerm_network_security_rule" "into_the_gateway" {
  for_each                    = local.into_the_gateway
  name                        = each.key
  resource_group_name         = local.group
  network_security_group_name = azurerm_network_security_group.gateway.name
  priority                    = each.value.priority
  direction                   = "Inbound"
  access                      = each.value.access
  protocol                    = each.value.protocol
  source_address_prefix       = each.value.from
  source_address_prefixes     = each.value.ranges
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = each.value.port
}

resource "azurerm_subnet_network_security_group_association" "gateway" {
  subnet_id                 = local.gateway_subnet_id
  network_security_group_id = azurerm_network_security_group.gateway.id

  depends_on = [azurerm_network_security_rule.into_the_gateway]
}

# ---- the gateway

locals {
  gateway_subnet_id = local.made ? azurerm_subnet.gateway[0].id : var.network.gateway_subnet_id
  # The one of the two it listens at.
  frontend = local.public ? "public" : "private"
}

# A gateway has an address of the internet either way; with 'private' nothing listens at it.
resource "azurerm_public_ip" "gateway" {
  name                = "${var.name}-gateway"
  resource_group_name = local.group
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  zones               = local.zones
  tags                = var.tags
}

# Who the gateway is, to read its certificate and nothing else.
resource "azurerm_user_assigned_identity" "gateway" {
  name                = "${var.name}-gateway"
  resource_group_name = local.group
  location            = var.location
  tags                = var.tags
}

resource "azurerm_role_assignment" "certificate" {
  scope                = "${data.azurerm_key_vault.this.id}/secrets/${var.certificate}"
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.gateway.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_application_gateway" "this" {
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  zones               = local.zones
  tags                = var.tags

  sku {
    name = "Standard_v2"
    tier = "Standard_v2"
  }
  autoscale_configuration {
    min_capacity = 1
    max_capacity = 10
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.gateway.id]
  }
  ssl_policy {
    policy_type = "Predefined"
    policy_name = "AppGwSslPolicy20220101S"
  }
  gateway_ip_configuration {
    name      = "gateway"
    subnet_id = local.gateway_subnet_id
  }
  frontend_ip_configuration {
    name                 = "public"
    public_ip_address_id = azurerm_public_ip.gateway.id
  }
  dynamic "frontend_ip_configuration" {
    for_each = local.public ? [] : [1]
    content {
      name      = "private"
      subnet_id = local.gateway_subnet_id
      # A gateway of this kind keeps an address that is said, and takes no other.
      private_ip_address_allocation = "Static"
      private_ip_address            = cidrhost(local.gateway_cidr, 10)
    }
  }
  frontend_port {
    name = "https"
    port = 443
  }
  ssl_certificate {
    name = "domain"
    # Without a version, so that a renewed one is taken.
    key_vault_secret_id = "${data.azurerm_key_vault.this.vault_uri}secrets/${var.certificate}"
  }
  http_listener {
    name                           = "https"
    frontend_ip_configuration_name = local.frontend
    frontend_port_name             = "https"
    protocol                       = "Https"
    ssl_certificate_name           = "domain"
  }
  backend_address_pool {
    name = "servers"
  }
  probe {
    name     = "ready"
    protocol = "Http"
    # Whichever name it asks by: a server tells anybody whether it is ready.
    host                = "localhost"
    path                = "/readyz"
    interval            = 15
    timeout             = 10
    unhealthy_threshold = 8
  }
  backend_http_settings {
    name                  = "servers"
    protocol              = "Http"
    port                  = 8017
    probe_name            = "ready"
    cookie_based_affinity = "Enabled"
    # A tunnel is one request for as long as it is open, and this bounds it whole. The most there is.
    request_timeout = 86400
    connection_draining {
      enabled           = true
      drain_timeout_sec = var.drain_seconds
    }
  }
  request_routing_rule {
    name                       = "servers"
    rule_type                  = "Basic"
    priority                   = 100
    http_listener_name         = "https"
    backend_address_pool_name  = "servers"
    backend_http_settings_name = "servers"
  }

  # Its certificate is one it may read, and its subnet has its rules, before it is there.
  depends_on = [azurerm_role_assignment.certificate, azurerm_subnet_network_security_group_association.gateway]
}
