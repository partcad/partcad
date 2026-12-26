# A PartCAD server on a GKE cluster that is there. docs/design/server.md, sections 13 and 14.1.

locals {
  iap    = contains(var.auth, "iap")
  public = var.exposure == "public"
  # Whoever the pod is, every script in it is.
  somebody = var.instance_identity || var.cache != null
  # What Google's load balancers and health checks come from.
  balancers = ["35.191.0.0/16", "130.211.0.0/22"]

  named = local.iap && try(var.iap.backend_service, "") != ""
  # The audience of IAP's assertions is the backend's number, and GKE makes the backend after
  # the server is there. Until it is known this is nobody's, and so is the server.
  audience = local.iap ? "/projects/${data.google_project.this[0].number}/global/backendServices/${local.named ? data.google_compute_backend_service.this[0].generated_id : 0}" : ""

  target = { group = "", kind = "Service", name = var.name }

  objects = [
    for object in [
      {
        apiVersion = "gateway.networking.k8s.io/v1"
        kind       = "Gateway"
        metadata = {
          name        = var.name
          annotations = { "networking.gke.io/certmap" = one(google_certificate_manager_certificate_map.this[*].name) }
        }
        spec = {
          gatewayClassName = "gke-l7-global-external-managed"
          addresses        = [{ type = "NamedAddress", value = one(google_compute_global_address.this[*].name) }]
          # The certificate is the annotation's.
          listeners = [{
            name          = "https"
            protocol      = "HTTPS"
            port          = 443
            allowedRoutes = { namespaces = { from = "Same" } }
          }]
        }
      },
      {
        apiVersion = "networking.gke.io/v1"
        kind       = "GCPGatewayPolicy"
        metadata   = { name = var.name }
        spec = {
          default   = { sslPolicy = one(google_compute_ssl_policy.this[*].name) }
          targetRef = { group = "gateway.networking.k8s.io", kind = "Gateway", name = var.name }
        }
      },
      {
        apiVersion = "networking.gke.io/v1"
        kind       = "HealthCheckPolicy"
        metadata   = { name = var.name }
        spec = {
          default = {
            checkIntervalSec = 15
            timeoutSec       = 10
            config           = { type = "HTTP", httpHealthCheck = { port = 8017, requestPath = var.replicas > 1 ? "/readyz" : "/healthz" } }
          }
          targetRef = local.target
        }
      },
      {
        apiVersion = "networking.gke.io/v1"
        kind       = "GCPBackendPolicy"
        metadata   = { name = var.name }
        spec = {
          default = merge(
            {
              # A tunnel is one response for as long as it is open, and this bounds it whole. The most there is.
              timeoutSec         = 86400
              connectionDraining = { drainingTimeoutSec = 60 }
            },
            # Two weeks, which is the most there is. GKE has no word for the cookie that outlives a change of
            # the group's size, so that one more server costs some of its users their warm one.
            var.replicas > 1 ? { sessionAffinity = { type = "GENERATED_COOKIE", cookieTtlSec = 1209600 } } : {},
            length(var.allowed_cidrs) > 0 ? { securityPolicy = one(google_compute_security_policy.this[*].name) } : {},
            local.iap ? { iap = { enabled = true } } : {},
          )
          targetRef = local.target
        }
      },
    ] : object if local.public
  ]

  values = merge(
    local.public ? {
      httpRoute = { enabled = true, parentRefs = [{ name = var.name, sectionName = "https" }] }
    } : {},
    var.exposure == "private" ? {
      service = {
        type                     = "LoadBalancer"
        port                     = 443
        annotations              = { "networking.gke.io/load-balancer-type" = "Internal" }
        loadBalancerSourceRanges = var.allowed_cidrs
        externalTrafficPolicy    = "Local"
      }
    } : {},
    {
      serviceAccount = merge(
        { name = var.name },
        local.somebody ? {
          annotations = { "iam.gke.io/gcp-service-account" = one(google_service_account.this[*].email) }
        } : {},
      )
    },
    # A node without Workload Identity would answer the pod as itself.
    local.somebody && !var.autopilot ? {
      nodeSelector = { "iam.gke.io/gke-metadata-server-enabled" = "true" }
    } : {},
  )
}

module "chart" {
  source             = "../chart"
  name               = var.name
  namespace          = var.namespace
  partcad_version    = var.partcad_version
  server_config      = var.server_config
  partcad_env        = merge(concat(module.cache[*].env, [var.partcad_env])...)
  workspaces         = var.workspaces
  auth               = local.iap ? ["proxy.jwt"] : var.auth
  auth_config        = local.iap ? { proxy = { jwt = { preset = "iap", audiences = [local.audience] } } } : {}
  oidc               = var.oidc
  domain             = var.domain
  exposure           = var.exposure
  allowed_cidrs      = var.allowed_cidrs
  reached_from       = local.public ? local.balancers : var.allowed_cidrs
  trusted_proxies    = local.public ? concat(local.balancers, ["${google_compute_global_address.this[0].address}/32"]) : []
  token_secret       = var.token_secret
  tls_secret         = local.public ? "" : var.tls_secret
  state_disk_gb      = var.state_disk_gb
  storage_class      = var.storage_class
  storage            = { provisioner = "pd.csi.storage.gke.io", parameters = { type = "pd-balanced" } }
  runtime_class_name = var.runtime_class_name
  replicas           = var.replicas
  resources          = var.resources
  cached             = var.cache != null
  # It is asked at the address a node is asked at.
  instance_identity = local.somebody
  values            = local.values
  objects           = local.objects
  chart_values      = var.chart_values
}

module "cache" {
  source        = "../cache-gcs"
  count         = var.cache != null ? 1 : 0
  name          = var.name
  cache         = var.cache
  readers       = var.cache_readers
  project       = var.project
  location      = ""
  server_member = google_service_account.this[0].member
  labels        = var.labels
}

# ---- who the server is, where it is to be somebody

resource "google_service_account" "this" {
  count        = local.somebody ? 1 : 0
  project      = var.project
  account_id   = "${var.name}-server"
  display_name = "PartCAD server ${var.name}"
}

resource "google_service_account_iam_member" "this" {
  count              = local.somebody ? 1 : 0
  service_account_id = google_service_account.this[0].name
  role               = "roles/iam.workloadIdentityUser"
  member             = "serviceAccount:${var.project}.svc.id.goog[${var.namespace}/${var.name}]"
}

# ---- the load balancer, which GKE makes of the Gateway

resource "google_compute_global_address" "this" {
  count   = local.public ? 1 : 0
  project = var.project
  name    = var.name
}

resource "google_certificate_manager_certificate" "this" {
  count   = local.public ? 1 : 0
  project = var.project
  name    = var.name
  labels  = var.labels
  managed {
    domains = [var.domain]
  }
}

resource "google_certificate_manager_certificate_map" "this" {
  count   = local.public ? 1 : 0
  project = var.project
  name    = var.name
  labels  = var.labels
}

resource "google_certificate_manager_certificate_map_entry" "this" {
  count        = local.public ? 1 : 0
  project      = var.project
  name         = var.name
  map          = google_certificate_manager_certificate_map.this[0].name
  certificates = [google_certificate_manager_certificate.this[0].id]
  hostname     = var.domain
  labels       = var.labels
}

resource "google_compute_ssl_policy" "this" {
  count           = local.public ? 1 : 0
  project         = var.project
  name            = var.name
  profile         = "MODERN"
  min_tls_version = "TLS_1_2"
}

resource "google_compute_security_policy" "this" {
  count   = local.public && length(var.allowed_cidrs) > 0 ? 1 : 0
  project = var.project
  name    = var.name

  dynamic "rule" {
    # A rule holds ten ranges.
    for_each = chunklist(var.allowed_cidrs, 10)
    content {
      action   = "allow"
      priority = 1000 + rule.key
      match {
        versioned_expr = "SRC_IPS_V1"
        config {
          src_ip_ranges = rule.value
        }
      }
    }
  }
  rule {
    action   = "deny(403)"
    priority = 2147483647
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
  }
}

# ---- IAP: who is let through, once there is a backend to let them through to

data "google_project" "this" {
  count      = local.iap ? 1 : 0
  project_id = var.project

  lifecycle {
    postcondition {
      condition     = local.public && var.iap != null
      error_message = "auth = [\"iap\"] is of a load balancer: it needs exposure = \"public\", and 'iap' to say who is let through."
    }
  }
}

data "google_compute_backend_service" "this" {
  count   = local.named ? 1 : 0
  project = var.project
  name    = var.iap.backend_service
}

resource "google_iap_web_backend_service_iam_binding" "this" {
  count               = local.named ? 1 : 0
  project             = var.project
  web_backend_service = var.iap.backend_service
  role                = "roles/iap.httpsResourceAccessor"
  members             = var.iap.members
}

resource "google_iap_settings" "this" {
  count = local.named ? 1 : 0
  name  = "projects/${data.google_project.this[0].number}/iap_web/compute/services/${var.iap.backend_service}"
  access_settings {
    oauth_settings {
      programmatic_clients = var.iap.programmatic_clients
    }
  }
}
