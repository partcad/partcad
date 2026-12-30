# Specifications 61 and 62 of docs/design/server.md, of a container on Azure, which is mocked: nothing is made.

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      subscription_id = "00000000-0000-0000-0000-000000000001"
    }
  }
}

mock_provider "azapi" {}

variables {
  name                = "partcad"
  resource_group_name = "cad"
  location            = "westeurope"
  server_principal_id = "00000000-0000-0000-0000-000000000002"
  tags                = {}
  readers             = ["00000000-0000-0000-0000-000000000003"]
  cache = {
    create         = true
    bucket         = ""
    prefix         = "partcad/"
    location       = ""
    resource_group = ""
    expire_days    = 30
    manage_access  = true
  }
}

run "one_that_is_made" {
  assert {
    condition     = output.made.private && output.made.days == 30
    error_message = "it is somebody's from outside, or what is in it stays"
  }
  assert {
    condition     = output.url == "az://${output.made.bucket}/partcad/" && output.env == { PC_CACHE_BUCKET = output.url }
    error_message = "it is not the one the server is told of"
  }
  assert {
    condition     = can(regex("^[a-z0-9]{3,24}$", azapi_resource.account[0].name)) && azapi_resource.account[0].body.properties.supportsHttpsTrafficOnly
    error_message = "Azure would not have it, or it is reached in the clear"
  }
  # What Azure says of an account it is asked nothing of: there is no key to it in the state.
  assert {
    condition     = alltrue([for one in [azapi_resource.account[0], azapi_resource.container[0], azapi_resource.expiry[0]] : length(one.response_export_values) == 0])
    error_message = "what Azure answers is kept"
  }
}

run "the_server_writes_and_the_readers_read" {
  assert {
    condition = { for one in output.granted : one.member => one.role } == {
      "00000000-0000-0000-0000-000000000002" = "Storage Blob Data Contributor"
      "00000000-0000-0000-0000-000000000003" = "Storage Blob Data Reader"
    }
    error_message = "a reader writes, or the server does not"
  }
  assert {
    condition = alltrue([
      for one in output.granted : one.scope == "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.Storage/storageAccounts/${azapi_resource.account[0].name}/blobServices/default/containers/cache" && endswith(one.under, ":path] StringStartsWith 'partcad/'))") &&
      alltrue([for action in ["read", "write", "add/action", "delete", "move/action"] : strcontains(one.under, "/blobs/${action}'}")])
    ])
    error_message = "somebody may do more than that"
  }
}

run "one_that_is_there" {
  variables {
    cache = { create = false, bucket = "acmecad/cache", prefix = "cad/", location = "", resource_group = "storage", expire_days = 90, manage_access = true }
  }
  assert {
    condition     = output.made == null && length(azapi_resource.account) + length(azapi_resource.container) + length(azapi_resource.expiry) == 0
    error_message = "it is changed"
  }
  assert {
    condition     = output.url == "az://acmecad/cache/cad/" && output.granted[0].scope == "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/storage/providers/Microsoft.Storage/storageAccounts/acmecad/blobServices/default/containers/cache"
    error_message = "it is another one"
  }
}

run "one_whose_access_is_somebody_else_s" {
  variables {
    cache = { create = false, bucket = "acmecad/cache", prefix = "cad/", location = "", resource_group = "", expire_days = 90, manage_access = false }
  }
  assert {
    condition     = length(output.granted) == 0
    error_message = "somebody is let"
  }
}

run "everybody_is_no_reader" {
  command = plan
  variables {
    readers = ["everybody"]
  }
  expect_failures = [var.readers]
}

run "an_account_is_no_container" {
  command = plan
  variables {
    cache = { create = false, bucket = "acmecad", prefix = "cad/", location = "", resource_group = "", expire_days = 90, manage_access = true }
  }
  expect_failures = [var.cache]
}
