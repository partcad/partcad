# The chart, installed as the modules for a cluster have it. What they share, and not a module to
# use on its own. docs/design/server.md, section 13.

locals {
  storage_class = var.storage_class != "" ? var.storage_class : "${var.name}-state"

  storage = [for made in [{
    apiVersion           = "storage.k8s.io/v1"
    kind                 = "StorageClass"
    metadata             = { name = local.storage_class }
    provisioner          = var.storage.provisioner
    parameters           = var.storage.parameters
    volumeBindingMode    = "WaitForFirstConsumer"
    allowVolumeExpansion = true
    # The state outlives the server.
    reclaimPolicy = "Retain"
  }] : made if var.storage_class == ""]

  # Where a cloud says who the caller is, and hands it the credentials of that: a node's, to
  # a pod that asks, unless the cluster was told not to. The second is Azure's own.
  identity = ["169.254.169.254/32", "168.63.129.16/32"]

  # What makes several of them one: nobody adds a workspace to one, or writes into one.
  fleet = { for key, value in { fixed = true } : key => value if var.replicas > 1 }
  workspaces = [
    for one in var.workspaces : merge(one, { for key, value in { readOnly = true } : key => value if var.replicas > 1 })
  ]

  values = merge(
    {
      fullnameOverride = var.name
      replicas         = var.replicas
      image            = { tag = var.partcad_version }
      hostnames        = compact([var.domain])
      auth             = var.auth
      trustedProxies   = var.trusted_proxies
      config = merge(
        { workspaces = merge(local.fleet, { list = local.workspaces }) },
        length(var.auth_config) > 0 || length(var.oidc) > 0 ? {
          auth = merge(var.auth_config, length(var.oidc) > 0 ? { oidc = var.oidc } : {})
        } : {},
        length(var.roles) > 0 ? { roles = var.roles } : {},
      )
      env              = var.partcad_env
      persistence      = { size = "${var.state_disk_gb}Gi", storageClass = local.storage_class }
      runtimeClassName = var.runtime_class_name
      tls              = { existingSecret = var.tls_secret }
      networkPolicy = {
        enabled = true
        from    = [for cidr in var.reached_from : { ipBlock = { cidr = cidr } }]
        # Anything, but who the node is. What is in the cluster is said beside what is not,
        # since some networks take an address block for the outside alone.
        egress = [
          for rule in [
            { to = [{ namespaceSelector = {} }] },
            { to = [{ ipBlock = { cidr = "0.0.0.0/0", except = local.identity } }] },
          ] : rule if !var.instance_identity
        ]
      }
      extraObjects = concat(local.storage, var.objects)
    },
    var.resources == null ? {} : { resources = var.resources },
    var.token_secret == null ? {} : {
      existingSecret = { name = var.token_secret.name, tokensKey = var.token_secret.key }
    },
    var.values,
  )
}

resource "helm_release" "this" {
  name             = var.name
  namespace        = var.namespace
  create_namespace = true
  # Of the same release as this module, which is used with the repository it is in.
  chart = "${path.module}/../../../helm/partcad-server"
  # Helm lays one over the other, a map into a map.
  values = [
    yamlencode(local.values),
    yamlencode({ config = var.server_config }),
    yamlencode(var.chart_values),
  ]
  # The image, and a volume that is made.
  timeout = 900

  lifecycle {
    precondition {
      condition     = !contains(var.auth, "token") || var.token_secret != null
      error_message = "auth has 'token': make one with 'pc server token add default --file tokens', put that file into a Secret of the namespace ('kubectl create secret generic partcad --from-file=tokens'), and name it in 'token_secret'. The server would otherwise say its first token in the pod's log, which a cluster keeps."
    }
    precondition {
      condition     = var.replicas == 1 || var.cached
      error_message = "'replicas' is more than one, which needs 'cache': without one each builds everything for itself."
    }
    precondition {
      condition     = var.exposure == "none" || var.domain != ""
      error_message = "exposure = \"${var.exposure}\" needs 'domain': the server refuses a request for a name it does not know itself by."
    }
    precondition {
      condition     = var.exposure != "private" || length(var.allowed_cidrs) > 0
      error_message = "exposure = \"private\" needs 'allowed_cidrs': the ranges of the network that may reach it."
    }
    precondition {
      condition     = !contains(var.auth, "oidc") || length(var.oidc) > 0
      error_message = "auth has 'oidc', and 'oidc' names no issuer."
    }
  }
}
