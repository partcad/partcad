# Several PartCAD servers on Azure that are one to whoever uses them: a scale set behind an
# Application Gateway that keeps each user on the machine that is warm for them.
# docs/design/server.md, sections 13.1 and 14.3. The gateway and the network are in gateway.tf.

locals {
  made   = var.network == null
  public = var.exposure == "public"
  token  = contains(var.auth, "token")
  entra  = contains(var.auth, "entra")

  group        = var.resource_group_name != "" ? var.resource_group_name : azurerm_resource_group.this[0].name
  subnet_id    = local.made ? azurerm_subnet.this[0].id : var.network.subnet_id
  gateway_cidr = local.made ? "10.80.1.0/24" : var.network.gateway_cidr
  zones        = length(var.zones) > 0 ? var.zones : null

  # Azure gives a machine a quarter of an hour's notice at the most, and five minutes at the least.
  notice = max(5, min(15, ceil(var.drain_seconds / 60) + 1))
  grace  = min(var.drain_seconds, local.notice * 60 - 60)

  secrets = { for name, secret in { tokens = local.token ? var.tokens_secret : "", config = var.config_secret } : name => secret if secret != "" }

  config = merge(
    {
      listen = [{
        address               = module.boot.address
        tlsTerminatedUpstream = true
        auth                  = distinct([for name in var.auth : name == "entra" ? "oidc" : name])
        trustedProxies        = [local.gateway_cidr]
      }]
      serverNames = compact([var.domain, "localhost"])
      shutdown    = { grace = local.grace }
      # The gateway ends a connection after a day, whatever is on it. The server does so before, between two requests.
      limits = { maxConnectionAge = 82800 }
    },
    length(var.warmup) > 0 ? { warmup = { workspaces = var.warmup, timeout = var.warmup_timeout } } : {},
    local.entra || contains(var.auth, "oidc") ? { auth = { oidc = concat(module.entra[*].issuer, var.oidc) } } : {},
    local.entra ? { roles = merge(module.entra[0].roles, {
      administrator = concat(module.entra[0].roles.administrator, local.token ? ["token:default"] : [])
    }) } : {},
  )
}

module "boot" {
  source            = "../vm-boot"
  partcad_version   = var.partcad_version
  config            = local.config
  server_config     = var.server_config
  workspaces        = var.workspaces
  partcad_env       = merge(concat(module.cache[*].env, [var.partcad_env])...)
  bind              = "0.0.0.0"
  instance_identity = var.instance_identity
  server_identity   = true
  runs_once         = true
  # By the disk's number, which the two kinds of controller a machine can have spell differently.
  state_device = "readlink -e /dev/disk/azure/data/by-lun/0 || readlink -e /dev/disk/azure/scsi1/lun0"

  fleet = {
    fetch_tokens = join("", [for name, secret in local.secrets : templatefile("${path.module}/secret.sh.tftpl", { vault = data.azurerm_key_vault.this.vault_uri, secret = secret, client_id = azurerm_user_assigned_identity.machine.client_id }) if name == "tokens"])
    fetch_config = join("", [for name, secret in local.secrets : templatefile("${path.module}/secret.sh.tftpl", { vault = data.azurerm_key_vault.this.vault_uri, secret = secret, client_id = azurerm_user_assigned_identity.machine.client_id }) if name == "config"])
    # The scale set asks '/readyz' itself.
    ready   = ""
    leaving = file("${path.module}/leaving.sh.tftpl")
    left    = file("${path.module}/left.sh.tftpl")
  }
}

module "cache" {
  source              = "../cache-azure"
  count               = var.cache != null ? 1 : 0
  name                = var.name
  cache               = var.cache
  readers             = var.cache_readers
  resource_group_name = local.group
  location            = var.location
  server_principal_id = azurerm_user_assigned_identity.machine.principal_id
  tags                = var.tags
}

module "entra" {
  source      = "../entra"
  count       = local.entra ? 1 : 0
  name        = var.name
  tenant_id   = data.azurerm_client_config.this.tenant_id
  entra_roles = var.entra_roles
}

data "azurerm_client_config" "this" {}

data "azurerm_key_vault" "this" {
  name                = var.key_vault.name
  resource_group_name = var.key_vault.resource_group_name
}

resource "azurerm_resource_group" "this" {
  count    = var.resource_group_name == "" ? 1 : 0
  name     = var.name
  location = var.location
  tags     = var.tags
}

# ---- who the machines are. One for all of them, there before the first is.

resource "azurerm_user_assigned_identity" "machine" {
  name                = "${var.name}-server"
  resource_group_name = local.group
  location            = var.location
  tags                = var.tags
}

# Each secret, and not the vault: what else is in it is none of theirs. What is in one, a machine
# reads itself, and Terraform does not.
resource "azurerm_role_assignment" "secrets" {
  for_each             = local.secrets
  scope                = "${data.azurerm_key_vault.this.id}/secrets/${each.value}"
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.machine.principal_id
  principal_type       = "ServicePrincipal"
}

# ---- the machines, each the same as the next

resource "azurerm_orchestrated_virtual_machine_scale_set" "this" {
  name                        = var.name
  resource_group_name         = local.group
  location                    = var.location
  zones                       = local.zones
  sku_name                    = var.vm_size
  instances                   = var.instances.min
  platform_fault_domain_count = 1
  tags                        = var.tags

  os_profile {
    custom_data = base64encode(module.boot.script)
    linux_configuration {
      admin_username                  = "partcad"
      disable_password_authentication = true
      computer_name_prefix            = var.name
      admin_ssh_key {
        username   = "partcad"
        public_key = var.ssh_public_key
      }
    }
  }
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.machine.id]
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
  # The sandboxes, the clones and the images: a cache, which goes with the machine.
  data_disk {
    lun                  = 0
    caching              = "ReadOnly"
    create_option        = "Empty"
    storage_account_type = "Premium_LRS"
    disk_size_gb         = var.state_disk_gb
  }
  network_interface {
    name                      = "server"
    primary                   = true
    network_security_group_id = azurerm_network_security_group.machine.id
    ip_configuration {
      name                                         = "server"
      primary                                      = true
      subnet_id                                    = local.subnet_id
      application_gateway_backend_address_pool_ids = [one(azurerm_application_gateway.this.backend_address_pool).id]
    }
  }

  # What says of a machine that it can be sent people, to the scale set as to the gateway.
  extension {
    name                               = "health"
    publisher                          = "Microsoft.ManagedServices"
    type                               = "ApplicationHealthLinux"
    type_handler_version               = "2.0"
    auto_upgrade_minor_version_enabled = true
    settings = jsonencode({
      protocol          = "http"
      port              = 8017
      requestPath       = "/readyz"
      intervalInSeconds = 15
      numberOfProbes    = 4
      gracePeriod       = min(14400, var.warmup_timeout + 900)
    })
  }
  automatic_instance_repair {
    enabled = true
    # With the time it takes to install Docker and to pull the image.
    grace_period = "PT${min(90, ceil(var.warmup_timeout / 60) + 15)}M"
  }
  termination_notification {
    enabled = true
    timeout = "PT${local.notice}M"
  }

  # Another release, or another configuration: a new one is ready before an old one is told to go.
  upgrade_mode = "Rolling"
  rolling_upgrade_policy {
    max_batch_instance_percent              = 20
    max_unhealthy_instance_percent          = 20
    max_unhealthy_upgraded_instance_percent = 20
    pause_time_between_batches              = "PT0S"
    maximum_surge_instances_enabled         = true
  }

  depends_on = [
    azurerm_role_assignment.secrets,
    azurerm_network_security_rule.nobody_else,
    azurerm_subnet_nat_gateway_association.this,
    azurerm_nat_gateway_public_ip_association.this,
  ]

  lifecycle {
    # How many there are is the autoscaler's to say.
    ignore_changes = [instances]
    precondition {
      condition     = length(base64encode(module.boot.script)) <= 65535
      error_message = "What a machine starts with is over the 64 KB that Azure takes: put some of 'server_config' into the PartCAD of the machines ('config_secret'), or have fewer workspaces."
    }
    precondition {
      condition     = try(module.boot.config.workspaces.fixed, false) && alltrue([for one in module.boot.config.workspaces.list : try(one.readOnly, false)])
      error_message = "'server_config' says otherwise of the workspaces. Several servers are one to whoever is sent to any of them while nobody adds a workspace to one ('fixed') or writes into one ('readOnly')."
    }
    precondition {
      condition     = var.domain != ""
      error_message = "This needs 'domain': a server refuses a request for a name it does not know itself by."
    }
    precondition {
      condition     = length(var.allowed_cidrs) > 0
      error_message = "This needs 'allowed_cidrs': who may reach the gateway."
    }
    precondition {
      condition     = var.drain_seconds <= 900
      error_message = "Azure gives a machine a quarter of an hour's notice at the most: 'drain_seconds' is 900 at most here."
    }
    precondition {
      condition     = !local.token || var.tokens_secret != ""
      error_message = "auth has 'token': make one with 'pc server token add default --file tokens', put that file into a secret of the key vault, and name that in 'tokens_secret'. A machine makes no token of its own, which no other would know."
    }
    precondition {
      condition     = !contains(var.auth, "oidc") || length(var.oidc) > 0
      error_message = "auth has 'oidc', and 'oidc' names no issuer."
    }
    precondition {
      condition     = var.cache != null
      error_message = "This needs 'cache' ({ create = true }): without one every machine builds everything for itself, and what it built goes with it."
    }
  }
}

resource "azurerm_monitor_autoscale_setting" "this" {
  name                = var.name
  resource_group_name = local.group
  location            = var.location
  target_resource_id  = azurerm_orchestrated_virtual_machine_scale_set.this.id
  tags                = var.tags

  profile {
    name = "busy"
    capacity {
      minimum = var.instances.min
      default = var.instances.min
      maximum = var.instances.max
    }
    # One more where they are busy, and one fewer where they would not be with one fewer.
    dynamic "rule" {
      for_each = { Increase = { operator = "GreaterThan", threshold = 60 }, Decrease = { operator = "LessThan", threshold = 25 } }
      content {
        metric_trigger {
          metric_name        = "Percentage CPU"
          metric_resource_id = azurerm_orchestrated_virtual_machine_scale_set.this.id
          time_grain         = "PT1M"
          time_window        = "PT5M"
          time_aggregation   = "Average"
          statistic          = "Average"
          operator           = rule.value.operator
          threshold          = rule.value.threshold
        }
        scale_action {
          direction = rule.key
          type      = "ChangeCount"
          value     = "1"
          cooldown  = "PT10M"
        }
      }
    }
  }
}
