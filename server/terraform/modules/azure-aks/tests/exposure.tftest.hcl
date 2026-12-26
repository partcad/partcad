# Specification 39 of docs/design/server.md, and who reaches the server. Azure, Entra and the
# cluster are mocked: nothing is made. What the chart makes of the values is server/tests'.

mock_provider "helm" {}

mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = {
      tenant_id = "00000000-0000-0000-0000-000000000002"
    }
  }
  mock_data "azurerm_resource_group" {
    defaults = {
      location = "westeurope"
    }
  }
  mock_resource "azurerm_user_assigned_identity" {
    defaults = {
      id           = "/subscriptions/00000000-0000-0000-0000-000000000001/resourceGroups/cad/providers/Microsoft.ManagedIdentity/userAssignedIdentities/partcad-server"
      client_id    = "00000000-0000-0000-0000-000000000008"
      principal_id = "00000000-0000-0000-0000-00000000000a"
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
  resource_group_name = "cad"
  token_secret        = { name = "partcad" }
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main" } }
  ]
}

run "nobody_reaches_it_but_in_the_cluster" {
  assert {
    condition     = !contains(keys(module.chart.values), "service") && !contains(keys(module.chart.values), "httpRoute") && length(module.chart.values.networkPolicy.from) == 0
    error_message = "there is a way in"
  }
  assert {
    condition     = strcontains(jsonencode(module.chart.values.networkPolicy.egress), "\"except\":[\"169.254.169.254/32\",\"168.63.129.16/32\"]") && length(azurerm_user_assigned_identity.this) == 0
    error_message = "a CAD script can be somebody to the cloud"
  }
}

run "the_network_it_is_in_reaches_it" {
  variables {
    exposure      = "private"
    domain        = "partcad.corp.example.com"
    allowed_cidrs = ["10.0.0.0/8"]
    tls_secret    = "partcad-tls"
  }
  assert {
    condition     = module.chart.values.service.annotations["service.beta.kubernetes.io/azure-load-balancer-internal"] == "true" && join(" ", module.chart.values.service.loadBalancerSourceRanges) == "10.0.0.0/8"
    error_message = "it is reached by others"
  }
  assert {
    condition     = module.chart.values.service.annotations["service.beta.kubernetes.io/azure-load-balancer-tcp-idle-timeout"] == "100"
    error_message = "a tunnel would be cut before it has to be"
  }
}

run "entra_says_who_is_calling" {
  variables {
    exposure          = "public"
    domain            = "partcad.example.com"
    auth              = ["entra"]
    token_secret      = null
    entra_roles       = { editor = ["00000000-0000-0000-0000-00000000000a"] }
    tls_secret        = "partcad-tls"
    instance_identity = true
    oidc_issuer_url   = "https://westeurope.oic.prod-aks.azure.com/1/2/"
  }
  assert {
    condition     = module.chart.values.config.auth.oidc[0].issuer == "https://login.microsoftonline.com/00000000-0000-0000-0000-000000000002/v2.0" && join(" ", module.chart.values.auth) == "oidc"
    error_message = "the server takes a token of another tenant's, or none"
  }
  assert {
    condition     = azurerm_federated_identity_credential.this[0].subject == "system:serviceaccount:partcad:partcad"
    error_message = "another pod is the server to the cloud"
  }
}

run "a_gateway_waits_as_long_as_it_takes" {
  variables {
    exposure = "public"
    domain   = "partcad.example.com"
    gateway = {
      name                               = "external"
      namespace                          = "gateways"
      cidrs                              = ["10.225.0.0/24"]
      application_gateway_for_containers = true
    }
  }
  assert {
    condition     = module.chart.values.httpRoute.timeout == "0s"
    error_message = "a tunnel would be cut before it has to be"
  }
  assert {
    condition     = join(" ", module.chart.values.trustedProxies) == "10.225.0.0/24" && module.chart.values.networkPolicy.from[0].ipBlock.cidr == "10.225.0.0/24" && !contains(keys(module.chart.values), "service")
    error_message = "every client would be one address, or there is a way past the gateway"
  }
}

run "nothing_crosses_in_the_clear" {
  command = plan
  variables {
    exposure = "public"
    domain   = "partcad.example.com"
  }
  expect_failures = [data.azurerm_client_config.this]
}

run "the_cache_is_the_pod_s" {
  variables {
    cache           = { create = true }
    cache_readers   = ["00000000-0000-0000-0000-000000000009"]
    oidc_issuer_url = "https://westeurope.oic.prod-aks.azure.com/1/2/"
  }
  assert {
    condition     = output.cache_url == module.chart.values.env.PC_CACHE_BUCKET && module.cache[0].made.private && length(module.cache[0].granted) == 2
    error_message = "the server is not told of a cache that is its own"
  }
  assert {
    condition     = module.chart.values.podLabels["azure.workload.identity/use"] == "true" && length(azurerm_federated_identity_credential.this) == 1 && strcontains(jsonencode(module.chart.values.networkPolicy.egress), "169.254.169.254/32")
    error_message = "the pod is nobody, or can be the node"
  }
}

run "a_cache_needs_the_cluster_s_issuer" {
  command = plan
  variables {
    cache = { create = true }
  }
  expect_failures = [data.azurerm_client_config.this]
}

run "several_are_one" {
  variables {
    exposure        = "public"
    domain          = "cad.example.com"
    allowed_cidrs   = ["198.51.100.0/24"]
    gateway         = { name = "gateway", cidrs = ["10.1.0.0/24"], application_gateway_for_containers = true }
    cache           = { bucket = "acmecad/cache" }
    oidc_issuer_url = "https://westeurope.oic.prod-aks.azure.com/1/2/"
    replicas        = 3
    resources       = { limits = { cpu = "15" } }
  }
  assert {
    condition     = module.chart.values.replicas == 3 && module.chart.values.config.workspaces.fixed && alltrue([for one in module.chart.values.config.workspaces.list : one.readOnly]) && module.chart.values.resources.limits.cpu == "15"
    error_message = "one of them could have what the others have not, or counts the cores of its node"
  }
  assert {
    condition     = [for one in module.chart.values.extraObjects : one.spec.default.sessionAffinity.affinityType if one.kind == "RoutePolicy"] == ["managed-cookie"]
    error_message = "a user would be a stranger each time"
  }
  assert {
    condition     = one([for one in module.chart.values.extraObjects : one.spec.default.http.path if one.kind == "HealthCheckPolicy"]) == "/readyz"
    error_message = "one that is not warm yet is sent somebody"
  }
}
