# A PartCAD server on an AKS cluster that is there. docs/design/server.md, sections 13 and 14.3.

locals {
  entra = contains(var.auth, "entra")
  token = contains(var.auth, "token")
  # Whoever the pod is, every script in it is. The node stays out of its reach either way: what a
  # pod is is a token in a file, which Entra takes.
  somebody = var.instance_identity || var.cache != null
  routed   = var.exposure == "public" && var.gateway != null
  # A load balancer of its own, which passes connections on and ends no TLS.
  balanced = var.exposure != "none" && !local.routed

  everybody = var.exposure == "public" && length(var.allowed_cidrs) == 0 ? ["0.0.0.0/0"] : var.allowed_cidrs

  values = merge(
    {
      serviceAccount = merge(
        { name = var.name },
        local.somebody ? {
          annotations = { "azure.workload.identity/client-id" = azurerm_user_assigned_identity.this[0].client_id }
        } : {},
      )
      podLabels = local.somebody ? { "azure.workload.identity/use" = "true" } : {}
    },
    local.balanced ? {
      service = {
        type = "LoadBalancer"
        port = 443
        annotations = merge(
          # Minutes, and the most there is. The server's ping, every 20 s, is what keeps a tunnel from being idle.
          { "service.beta.kubernetes.io/azure-load-balancer-tcp-idle-timeout" = "100" },
          var.exposure == "private" ? { "service.beta.kubernetes.io/azure-load-balancer-internal" = "true" } : {},
        )
        loadBalancerSourceRanges = var.allowed_cidrs
        externalTrafficPolicy    = "Local"
      }
    } : {},
    local.routed ? {
      httpRoute = {
        enabled = true
        parentRefs = [merge(
          { name = var.gateway.name },
          var.gateway.namespace != null ? { namespace = var.gateway.namespace } : {},
          var.gateway.section_name != null ? { sectionName = var.gateway.section_name } : {},
        )]
        # None: a tunnel is one request for as long as it is open.
        timeout = "0s"
      }
    } : {},
  )

  objects = [
    for object in [
      {
        apiVersion = "alb.networking.azure.io/v1"
        kind       = "HealthCheckPolicy"
        metadata   = { name = var.name }
        spec = {
          targetRef = { group = "", kind = "Service", name = var.name }
          default = {
            interval = "15s"
            timeout  = "10s"
            http     = { path = var.replicas > 1 ? "/readyz" : "/healthz" }
          }
        }
      },
      {
        apiVersion = "alb.networking.azure.io/v1"
        kind       = "RoutePolicy"
        metadata   = { name = var.name }
        spec = {
          targetRef = { group = "gateway.networking.k8s.io", kind = "HTTPRoute", name = var.name }
          default   = { sessionAffinity = { affinityType = "managed-cookie", cookieDuration = "604800s" } }
        }
      },
    ] : object if local.routed && try(var.gateway.application_gateway_for_containers, false) && (object.kind != "RoutePolicy" || var.replicas > 1)
  ]
}

module "chart" {
  source             = "../chart"
  name               = var.name
  namespace          = var.namespace
  partcad_version    = var.partcad_version
  server_config      = var.server_config
  partcad_env        = merge(concat(module.cache[*].env, [var.partcad_env])...)
  workspaces         = var.workspaces
  auth               = distinct([for name in var.auth : name == "entra" ? "oidc" : name])
  auth_config        = {}
  oidc               = concat(module.entra[*].issuer, var.oidc)
  domain             = var.domain
  exposure           = var.exposure
  allowed_cidrs      = var.allowed_cidrs
  reached_from       = local.routed ? var.gateway.cidrs : local.balanced ? local.everybody : []
  trusted_proxies    = local.routed ? var.gateway.cidrs : []
  token_secret       = var.token_secret
  tls_secret         = local.routed ? "" : var.tls_secret
  state_disk_gb      = var.state_disk_gb
  storage_class      = var.storage_class
  storage            = { provisioner = "disk.csi.azure.com", parameters = { skuName = "Premium_LRS" } }
  runtime_class_name = var.runtime_class_name
  replicas           = var.replicas
  resources          = var.resources
  cached             = var.cache != null
  instance_identity  = var.instance_identity
  values             = local.values
  objects            = local.objects
  chart_values       = var.chart_values

  roles = local.entra ? merge(module.entra[0].roles, {
    administrator = concat(module.entra[0].roles.administrator, local.token ? ["token:default"] : [])
  }) : {}

  # The pod is given who it is as it starts.
  depends_on = [azurerm_federated_identity_credential.this]
}

module "cache" {
  source              = "../cache-azure"
  count               = var.cache != null ? 1 : 0
  name                = var.name
  cache               = var.cache
  readers             = var.cache_readers
  resource_group_name = var.resource_group_name
  location            = data.azurerm_resource_group.this.location
  server_principal_id = azurerm_user_assigned_identity.this[0].principal_id
  tags                = var.tags
}

module "entra" {
  source      = "../entra"
  count       = local.entra ? 1 : 0
  name        = var.name
  tenant_id   = data.azurerm_client_config.this.tenant_id
  entra_roles = var.entra_roles
}

data "azurerm_client_config" "this" {
  lifecycle {
    postcondition {
      condition     = !local.balanced || var.tls_secret != ""
      error_message = "exposure = \"${var.exposure}\" needs 'tls_secret', the certificate the server serves, or a 'gateway' to be behind: a token would cross in the clear."
    }
    postcondition {
      condition     = !local.somebody || var.oidc_issuer_url != ""
      error_message = "'cache' and 'instance_identity' need the 'oidc_issuer_url' of the cluster, which has workload identity."
    }
  }
}

# The cluster itself is not looked up: what Azure says of one has a key to it.
data "azurerm_resource_group" "this" {
  name = var.resource_group_name
}

# ---- who the server is, where it is to be somebody

resource "azurerm_user_assigned_identity" "this" {
  count               = local.somebody ? 1 : 0
  name                = "${var.name}-server"
  resource_group_name = var.resource_group_name
  location            = data.azurerm_resource_group.this.location
  tags                = var.tags
}

resource "azurerm_federated_identity_credential" "this" {
  count                     = local.somebody ? 1 : 0
  name                      = "${var.name}-server"
  user_assigned_identity_id = azurerm_user_assigned_identity.this[0].id
  audience                  = ["api://AzureADTokenExchange"]
  issuer                    = var.oidc_issuer_url
  subject                   = "system:serviceaccount:${var.namespace}:${var.name}"
}
