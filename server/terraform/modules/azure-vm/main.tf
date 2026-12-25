# A PartCAD server on one Azure machine: Docker, the image, and a disk that outlives both.
# docs/design/server.md, sections 13 and 14.3.

locals {
  made   = var.network == null
  public = var.exposure == "public"
  token  = contains(var.auth, "token")
  entra  = contains(var.auth, "entra")
  # A Bastion's subnet has this name, and is a subnet of its own.
  bastion_cidr = local.made ? (var.bastion ? "10.80.1.0/26" : "") : var.network.bastion_cidr

  group     = var.resource_group_name != "" ? var.resource_group_name : azurerm_resource_group.this[0].name
  subnet_id = local.made ? azurerm_subnet.this[0].id : var.network.subnet_id

  # What an application here says of a caller, in the claim 'roles' of a token for it.
  app_roles = {
    administrator = "Administers the server: its workspaces and its tokens."
    editor        = "Changes the workspaces."
    viewer        = "Looks at the workspaces."
  }
  entra_issuers = local.entra ? [{
    alias     = "entra"
    issuer    = "https://login.microsoftonline.com/${data.azurerm_client_config.this.tenant_id}/v2.0"
    audiences = [azuread_application.this[0].client_id, "api://${azuread_application.this[0].client_id}"]
    clientId  = azuread_application.this[0].client_id
    scopes    = ["openid", "offline_access", "api://${azuread_application.this[0].client_id}/access"]
    claims    = { principal = "oid", name = "preferred_username", groups = "roles" }
  }] : []

  config = merge(
    {
      listen = [merge(
        {
          address               = "0.0.0.0:8017"
          tlsTerminatedUpstream = true
          auth                  = distinct([for name in var.auth : name == "entra" ? "oidc" : name])
        },
        # Caddy, on the machine itself, which a container sees at Docker's own address.
        var.exposure == "none" ? {} : { trustedProxies = ["172.17.0.1/32"] },
      )]
      serverNames = compact([var.domain, "localhost"])
    },
    local.entra || contains(var.auth, "oidc") ? { auth = { oidc = concat(local.entra_issuers, var.oidc) } } : {},
    local.entra ? { roles = {
      administrator = concat(["group:administrator"], local.token ? ["token:default"] : [])
      editor        = ["group:editor"]
      viewer        = ["group:viewer"]
    } } : {},
  )
}

module "boot" {
  source            = "../vm-boot"
  partcad_version   = var.partcad_version
  config            = local.config
  server_config     = var.server_config
  workspaces        = var.workspaces
  partcad_env       = var.partcad_env
  bind              = "127.0.0.1"
  caddy             = { none = "", private = "internal", public = "acme" }[var.exposure]
  domain            = var.domain
  instance_identity = var.instance_identity
  runs_once         = true
  # By the disk's number, which the two kinds of controller a machine can have spell differently.
  state_device = "readlink -e /dev/disk/azure/data/by-lun/0 || readlink -e /dev/disk/azure/scsi1/lun0"

  publish_token = local.token ? templatefile("${path.module}/publish-token.sh.tftpl", {
    vault = azurerm_key_vault.this[0].vault_uri
  }) : ""
}

data "azurerm_client_config" "this" {}

resource "azurerm_resource_group" "this" {
  count    = var.resource_group_name == "" ? 1 : 0
  name     = var.name
  location = var.location
  tags     = var.tags
}

# ---- the network, where there is none to be in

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

resource "azurerm_public_ip" "outbound" {
  count               = local.made && !local.public ? 1 : 0
  name                = "${var.name}-outbound"
  resource_group_name = local.group
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = var.tags
}

resource "azurerm_nat_gateway" "this" {
  count               = local.made && !local.public ? 1 : 0
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  sku_name            = "Standard"
  tags                = var.tags
}

resource "azurerm_nat_gateway_public_ip_association" "this" {
  count                = local.made && !local.public ? 1 : 0
  nat_gateway_id       = azurerm_nat_gateway.this[0].id
  public_ip_address_id = azurerm_public_ip.outbound[0].id
}

resource "azurerm_subnet_nat_gateway_association" "this" {
  count          = local.made && !local.public ? 1 : 0
  subnet_id      = azurerm_subnet.this[0].id
  nat_gateway_id = azurerm_nat_gateway.this[0].id
}

resource "azurerm_subnet" "bastion" {
  count                = local.made && var.bastion ? 1 : 0
  name                 = "AzureBastionSubnet"
  resource_group_name  = local.group
  virtual_network_name = azurerm_virtual_network.this[0].name
  address_prefixes     = [local.bastion_cidr]
}

resource "azurerm_public_ip" "bastion" {
  count               = local.made && var.bastion ? 1 : 0
  name                = "${var.name}-bastion"
  resource_group_name = local.group
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = var.tags
}

resource "azurerm_bastion_host" "this" {
  count               = local.made && var.bastion ? 1 : 0
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  # The least that a program other than a browser gets through.
  sku               = "Standard"
  tunneling_enabled = true
  tags              = var.tags
  ip_configuration {
    name                 = "bastion"
    subnet_id            = azurerm_subnet.bastion[0].id
    public_ip_address_id = azurerm_public_ip.bastion[0].id
  }
}

# ---- who reaches it

resource "azurerm_network_security_group" "this" {
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  tags                = var.tags
}

resource "azurerm_network_security_rule" "ssh" {
  count                       = local.bastion_cidr != "" ? 1 : 0
  name                        = "ssh-by-bastion"
  resource_group_name         = local.group
  network_security_group_name = azurerm_network_security_group.this.name
  priority                    = 100
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = local.bastion_cidr
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "22"
}

resource "azurerm_network_security_rule" "https" {
  count                       = var.exposure != "none" ? 1 : 0
  name                        = "https"
  resource_group_name         = local.group
  network_security_group_name = azurerm_network_security_group.this.name
  priority                    = 110
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefixes     = var.allowed_cidrs
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "443"
}

# Who signs the certificate asks for proof on this port, from addresses it does not tell.
# Caddy answers that, and sends everybody else to 443, which is for 'allowed_cidrs'.
resource "azurerm_network_security_rule" "certificate" {
  count                       = local.public ? 1 : 0
  name                        = "certificate"
  resource_group_name         = local.group
  network_security_group_name = azurerm_network_security_group.this.name
  priority                    = 120
  direction                   = "Inbound"
  access                      = "Allow"
  protocol                    = "Tcp"
  source_address_prefix       = "Internet"
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "80"
}

# Azure lets a whole virtual network in, and what is peered with it, unless it is told not to.
resource "azurerm_network_security_rule" "nobody_else" {
  name                        = "nobody-else"
  resource_group_name         = local.group
  network_security_group_name = azurerm_network_security_group.this.name
  priority                    = 4096
  direction                   = "Inbound"
  access                      = "Deny"
  protocol                    = "*"
  source_address_prefix       = "*"
  source_port_range           = "*"
  destination_address_prefix  = "*"
  destination_port_range      = "*"
}

resource "azurerm_public_ip" "this" {
  count               = local.public ? 1 : 0
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  allocation_method   = "Static"
  sku                 = "Standard"
  # The most there is. The server's ping, every 20 s, is what keeps a tunnel from being idle.
  idle_timeout_in_minutes = 30
  tags                    = var.tags
}

resource "azurerm_network_interface" "this" {
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  tags                = var.tags
  ip_configuration {
    name                          = "server"
    subnet_id                     = local.subnet_id
    private_ip_address_allocation = "Dynamic"
    public_ip_address_id          = try(azurerm_public_ip.this[0].id, null)
  }
}

resource "azurerm_network_interface_security_group_association" "this" {
  network_interface_id      = azurerm_network_interface.this.id
  network_security_group_id = azurerm_network_security_group.this.id
}

# ---- the machine

resource "azurerm_managed_disk" "state" {
  name                          = "${var.name}-state"
  resource_group_name           = local.group
  location                      = var.location
  zone                          = var.zone
  storage_account_type          = "Premium_LRS"
  create_option                 = "Empty"
  disk_size_gb                  = var.state_disk_gb
  public_network_access_enabled = false
  network_access_policy         = "DenyAll"
  tags                          = var.tags
}

resource "azurerm_linux_virtual_machine" "this" {
  name                            = var.name
  resource_group_name             = local.group
  location                        = var.location
  zone                            = var.zone
  size                            = var.vm_size
  network_interface_ids           = [azurerm_network_interface.this.id]
  admin_username                  = "partcad"
  disable_password_authentication = true
  custom_data                     = base64encode(module.boot.script)
  secure_boot_enabled             = true
  vtpm_enabled                    = true
  tags                            = var.tags

  admin_ssh_key {
    username   = "partcad"
    public_key = var.ssh_public_key
  }
  identity {
    type = "SystemAssigned"
  }
  source_image_reference {
    publisher = "Canonical"
    offer     = "ubuntu-24_04-lts"
    sku       = "server"
    version   = "latest"
  }
  os_disk {
    caching              = "ReadWrite"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = 30
  }

  # The rules are there before the machine is.
  depends_on = [
    azurerm_network_interface_security_group_association.this,
    azurerm_network_security_rule.nobody_else,
    azurerm_subnet_nat_gateway_association.this,
    azurerm_nat_gateway_public_ip_association.this,
  ]

  lifecycle {
    precondition {
      condition     = length(base64encode(module.boot.script)) <= 65535
      error_message = "What the machine starts with is over the 64 KB that Azure takes: put some of 'server_config' or 'workspaces' into the server itself ('pc --remote <name> server workspace add')."
    }
    precondition {
      condition     = var.exposure == "none" || var.domain != ""
      error_message = "exposure = \"${var.exposure}\" needs 'domain': the server refuses a request for a name it does not know itself by."
    }
    precondition {
      condition     = var.exposure == "none" || length(var.allowed_cidrs) > 0
      error_message = "exposure = \"${var.exposure}\" needs 'allowed_cidrs': who may reach it."
    }
    precondition {
      condition     = !contains(var.auth, "oidc") || length(var.oidc) > 0
      error_message = "auth has 'oidc', and 'oidc' names no issuer."
    }
  }
}

resource "azurerm_virtual_machine_data_disk_attachment" "state" {
  managed_disk_id    = azurerm_managed_disk.state.id
  virtual_machine_id = azurerm_linux_virtual_machine.this.id
  lun                = 0
  caching            = "ReadOnly"
}

# A login to the machine is somebody's own.
resource "azurerm_virtual_machine_extension" "ssh" {
  count                      = length(var.ssh_users) > 0 ? 1 : 0
  name                       = "AADSSHLoginForLinux"
  virtual_machine_id         = azurerm_linux_virtual_machine.this.id
  publisher                  = "Microsoft.Azure.ActiveDirectory"
  type                       = "AADSSHLoginForLinux"
  type_handler_version       = "1.0"
  auto_upgrade_minor_version = true
  tags                       = var.tags
}

resource "azurerm_role_assignment" "ssh" {
  for_each             = toset(var.ssh_users)
  scope                = azurerm_linux_virtual_machine.this.id
  role_definition_name = "Virtual Machine Administrator Login"
  principal_id         = each.value
}

# ---- the first token: the machine makes it and puts it here, and Terraform never sees it.
#      The vault is for this alone, since what lets the machine write lets it read.

resource "azurerm_key_vault" "this" {
  count = local.token ? 1 : 0
  # Of everybody's vaults, and 24 characters at most.
  name                       = "${substr(var.name, 0, 14)}-${substr(sha256("${data.azurerm_client_config.this.subscription_id}/${local.group}/${var.name}"), 0, 8)}"
  resource_group_name        = local.group
  location                   = var.location
  tenant_id                  = data.azurerm_client_config.this.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  tags                       = var.tags
}

resource "azurerm_role_assignment" "token" {
  count                = local.token ? 1 : 0
  scope                = azurerm_key_vault.this[0].id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = azurerm_linux_virtual_machine.this.identity[0].principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "token_readers" {
  for_each             = local.token ? toset(var.token_readers) : toset([])
  scope                = azurerm_key_vault.this[0].id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = each.value
}

# ---- Entra: the application this server is to the tenant, which 'pc remote login' logs in to

data "azuread_client_config" "this" {
  count = local.entra ? 1 : 0
}

resource "azuread_application" "this" {
  count            = local.entra ? 1 : 0
  display_name     = "PartCAD server ${var.name}"
  sign_in_audience = "AzureADMyOrg"
  owners           = [data.azuread_client_config.this[0].object_id]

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
  count          = local.entra ? 1 : 0
  application_id = azuread_application.this[0].id
  identifier_uri = "api://${azuread_application.this[0].client_id}"
}

resource "azuread_service_principal" "this" {
  count     = local.entra ? 1 : 0
  client_id = azuread_application.this[0].client_id
  owners    = [data.azuread_client_config.this[0].object_id]
  # Nobody has a token for it who was given no role in it.
  app_role_assignment_required = true
}

resource "azuread_app_role_assignment" "this" {
  for_each = local.entra ? {
    for pair in flatten([for role, who in var.entra_roles : [for one in who : { role = role, who = one }]]) :
    "${pair.role}/${pair.who}" => pair
  } : {}
  app_role_id         = uuidv5("url", "https://partcad.org/server/role/${each.value.role}")
  principal_object_id = each.value.who
  resource_object_id  = azuread_service_principal.this[0].object_id
}
