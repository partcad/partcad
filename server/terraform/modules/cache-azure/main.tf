locals {
  made  = var.cache.create
  named = split("/", var.cache.bucket)
  # Of everybody's accounts, in 24 letters and digits at most.
  account   = local.made ? "${substr(replace(var.name, "-", ""), 0, 10)}cache${substr(sha256("${data.azurerm_client_config.this.subscription_id}/${local.group}/${var.name}"), 0, 8)}" : local.named[0]
  container = local.made ? "cache" : local.named[1]
  group     = var.cache.resource_group != "" ? var.cache.resource_group : var.resource_group_name
  location  = var.cache.location != "" ? var.cache.location : var.location
  url       = "az://${local.account}/${local.container}/${var.cache.prefix}"
  granted   = var.cache.manage_access

  group_id     = "/subscriptions/${data.azurerm_client_config.this.subscription_id}/resourceGroups/${local.group}"
  account_id   = "${local.group_id}/providers/Microsoft.Storage/storageAccounts/${local.account}"
  container_id = "${local.account_id}/blobServices/default/containers/${local.container}"

  # Whoever reads or writes does it under the prefix. A listing is let through: the cache asks
  # for none, and the names it would give are what a reader of it could see anyway.
  blobs = "Microsoft.Storage/storageAccounts/blobServices/containers/blobs"
  under = join(" ", [
    "((", join(" AND ", concat(
      ["!(ActionMatches{'${local.blobs}/read'} AND NOT SubOperationMatches{'Blob.List'})"],
      [for action in ["write", "add/action", "delete", "move/action"] : "!(ActionMatches{'${local.blobs}/${action}'})"],
    )), ")",
    "OR (@Resource[${local.blobs}:path] StringStartsWith '${var.cache.prefix}'))",
  ])
}

data "azurerm_client_config" "this" {}

# ---- the account, where there is none: nobody's from outside, and rebuilt from nothing if it goes.
#      Not 'azurerm_storage_account', which writes the account's keys into the state of
#      Terraform, whether or not anybody may use them.

resource "azapi_resource" "account" {
  count     = local.made ? 1 : 0
  type      = "Microsoft.Storage/storageAccounts@2023-05-01"
  name      = local.account
  parent_id = local.group_id
  location  = local.location
  tags      = var.tags
  body = {
    kind = "StorageV2"
    sku  = { name = "Standard_LRS" }
    properties = {
      accessTier = "Hot"
      # Nobody has a key to it: who somebody is is what lets them in.
      allowSharedKeyAccess         = false
      allowBlobPublicAccess        = false
      defaultToOAuthAuthentication = true
      minimumTlsVersion            = "TLS1_2"
      supportsHttpsTrafficOnly     = true
    }
  }
  response_export_values = []
}

resource "azapi_resource" "container" {
  count     = local.made ? 1 : 0
  type      = "Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01"
  name      = local.container
  parent_id = "${local.account_id}/blobServices/default"
  body = {
    properties = { publicAccess = "None" }
  }
  response_export_values = []

  depends_on = [azapi_resource.account]
}

resource "azapi_resource" "expiry" {
  count     = local.made ? 1 : 0
  type      = "Microsoft.Storage/storageAccounts/managementPolicies@2023-05-01"
  name      = "default"
  parent_id = local.account_id
  body = {
    properties = {
      policy = {
        rules = [{
          name    = "expire"
          type    = "Lifecycle"
          enabled = true
          definition = {
            filters = { blobTypes = ["blockBlob"], prefixMatch = ["${local.container}/"] }
            # Of when it was written: a read does not renew one, and one that is still wanted is built again.
            actions = { baseBlob = { delete = { daysAfterModificationGreaterThan = var.cache.expire_days } } }
          }
        }]
      }
    }
  }
  response_export_values = []

  depends_on = [azapi_resource.container]
}

# ---- who writes it: the server, and nobody else; and who reads it

resource "azurerm_role_assignment" "server" {
  count                = local.granted ? 1 : 0
  scope                = local.container_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = var.server_principal_id
  principal_type       = "ServicePrincipal"
  condition_version    = "2.0"
  condition            = local.under

  depends_on = [azapi_resource.container]
}

resource "azurerm_role_assignment" "reader" {
  for_each             = toset(local.granted ? var.readers : [])
  scope                = local.container_id
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = each.value
  condition_version    = "2.0"
  condition            = local.under

  depends_on = [azapi_resource.container]
}
