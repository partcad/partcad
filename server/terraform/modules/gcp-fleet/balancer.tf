# The load balancer: a global one with 'public', and one of the region's with 'private'. Each keeps
# a user on their machine by a cookie that names it, and not by a hash over the machines there are,
# which would lose everybody's place whenever the group grows.

locals {
  # Two weeks, which is the most there is.
  cookie_seconds = 1209600
  # A rule holds ten ranges.
  ranges = chunklist(var.allowed_cidrs, 10)
}

# ---- public

resource "google_compute_global_address" "this" {
  count   = local.public ? 1 : 0
  project = var.project
  name    = var.name
}

resource "google_compute_managed_ssl_certificate" "this" {
  count   = local.public ? 1 : 0
  project = var.project
  name    = var.name
  managed {
    domains = [var.domain]
  }
}

resource "google_compute_security_policy" "this" {
  count   = local.public && length(var.allowed_cidrs) > 0 ? 1 : 0
  project = var.project
  name    = var.name

  dynamic "rule" {
    for_each = local.ranges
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

resource "google_compute_backend_service" "this" {
  count                 = local.public ? 1 : 0
  project               = var.project
  name                  = "${var.name}-server"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTP"
  port_name             = "http"
  health_checks         = [google_compute_health_check.this.id]
  security_policy       = try(google_compute_security_policy.this[0].id, null)
  # A tunnel is one response for as long as it is open, and this bounds it whole. The most there is.
  timeout_sec                     = 86400
  connection_draining_timeout_sec = var.drain_seconds
  session_affinity                = "STRONG_COOKIE_AFFINITY"
  strong_session_affinity_cookie {
    name = "partcad-machine"
    path = "/"
    ttl {
      seconds = local.cookie_seconds
    }
  }
  backend {
    group           = google_compute_region_instance_group_manager.this.instance_group
    balancing_mode  = "UTILIZATION"
    capacity_scaler = 1.0
  }
  log_config {
    enable      = true
    sample_rate = 1.0
  }
  iap {
    enabled = local.iap
  }
}

resource "google_compute_url_map" "this" {
  count           = local.public ? 1 : 0
  project         = var.project
  name            = var.name
  default_service = google_compute_backend_service.this[0].id
}

resource "google_compute_ssl_policy" "this" {
  count           = local.public ? 1 : 0
  project         = var.project
  name            = var.name
  profile         = "MODERN"
  min_tls_version = "TLS_1_2"
}

resource "google_compute_target_https_proxy" "this" {
  count            = local.public ? 1 : 0
  project          = var.project
  name             = var.name
  url_map          = google_compute_url_map.this[0].id
  ssl_certificates = [google_compute_managed_ssl_certificate.this[0].id]
  ssl_policy       = google_compute_ssl_policy.this[0].id
}

resource "google_compute_global_forwarding_rule" "this" {
  count                 = local.public ? 1 : 0
  project               = var.project
  name                  = var.name
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.this[0].id
  port_range            = "443"
  target                = google_compute_target_https_proxy.this[0].id
  labels                = var.labels
}

# ---- IAP: who is let through, and as which clients they may come without a browser

resource "google_iap_web_backend_service_iam_binding" "this" {
  count               = local.iap ? 1 : 0
  project             = var.project
  web_backend_service = google_compute_backend_service.this[0].name
  role                = "roles/iap.httpsResourceAccessor"
  members             = var.iap.members
}

data "google_project" "this" {
  count      = local.iap ? 1 : 0
  project_id = var.project
}

resource "google_iap_settings" "this" {
  count = local.iap ? 1 : 0
  name  = "projects/${data.google_project.this[0].number}/iap_web/compute/services/${google_compute_backend_service.this[0].name}"
  access_settings {
    oauth_settings {
      programmatic_clients = var.iap.programmatic_clients
    }
  }
}

# ---- private

resource "google_compute_address" "this" {
  count        = local.public ? 0 : 1
  project      = var.project
  name         = var.name
  region       = var.region
  subnetwork   = local.subnetwork
  address_type = "INTERNAL"
  purpose      = "SHARED_LOADBALANCER_VIP"
}

resource "google_compute_region_security_policy" "this" {
  count   = local.public ? 0 : 1
  project = var.project
  region  = var.region
  name    = var.name
  type    = "CLOUD_ARMOR"
}

resource "google_compute_region_security_policy_rule" "allowed" {
  count           = local.public ? 0 : length(local.ranges)
  project         = var.project
  region          = var.region
  security_policy = google_compute_region_security_policy.this[0].name
  action          = "allow"
  priority        = 1000 + count.index
  match {
    versioned_expr = "SRC_IPS_V1"
    config {
      src_ip_ranges = local.ranges[count.index]
    }
  }
}

# Before the rule a policy is made with, which lets everybody.
resource "google_compute_region_security_policy_rule" "nobody_else" {
  count           = local.public ? 0 : 1
  project         = var.project
  region          = var.region
  security_policy = google_compute_region_security_policy.this[0].name
  action          = "deny(403)"
  priority        = 2147483646
  match {
    versioned_expr = "SRC_IPS_V1"
    config {
      src_ip_ranges = ["*"]
    }
  }
}

resource "google_compute_region_backend_service" "this" {
  count                           = local.public ? 0 : 1
  project                         = var.project
  region                          = var.region
  name                            = "${var.name}-server"
  load_balancing_scheme           = "INTERNAL_MANAGED"
  protocol                        = "HTTP"
  port_name                       = "http"
  health_checks                   = [google_compute_health_check.this.id]
  security_policy                 = google_compute_region_security_policy.this[0].id
  timeout_sec                     = 86400
  connection_draining_timeout_sec = var.drain_seconds
  session_affinity                = "STRONG_COOKIE_AFFINITY"
  strong_session_affinity_cookie {
    name = "partcad-machine"
    path = "/"
    ttl {
      seconds = local.cookie_seconds
    }
  }
  backend {
    group           = google_compute_region_instance_group_manager.this.instance_group
    balancing_mode  = "UTILIZATION"
    capacity_scaler = 1.0
  }

  # It refuses whom it is to before it is anybody's way in.
  depends_on = [google_compute_region_security_policy_rule.allowed, google_compute_region_security_policy_rule.nobody_else]
}

resource "google_compute_region_url_map" "this" {
  count           = local.public ? 0 : 1
  project         = var.project
  region          = var.region
  name            = var.name
  default_service = google_compute_region_backend_service.this[0].id
}

resource "google_compute_region_ssl_policy" "this" {
  count           = local.public ? 0 : 1
  project         = var.project
  region          = var.region
  name            = var.name
  profile         = "MODERN"
  min_tls_version = "TLS_1_2"
}

resource "google_compute_region_target_https_proxy" "this" {
  count                            = local.public ? 0 : 1
  project                          = var.project
  region                           = var.region
  name                             = var.name
  url_map                          = google_compute_region_url_map.this[0].id
  ssl_policy                       = google_compute_region_ssl_policy.this[0].id
  ssl_certificates                 = strcontains(var.certificate, "/sslCertificates/") ? [var.certificate] : null
  certificate_manager_certificates = strcontains(var.certificate, "/sslCertificates/") ? null : [var.certificate]
}

resource "google_compute_forwarding_rule" "this" {
  count                 = local.public ? 0 : 1
  project               = var.project
  region                = var.region
  name                  = var.name
  load_balancing_scheme = "INTERNAL_MANAGED"
  network               = local.network
  subnetwork            = local.subnetwork
  ip_address            = google_compute_address.this[0].id
  port_range            = "443"
  target                = google_compute_region_target_https_proxy.this[0].id
  labels                = var.labels

  # Its proxies are somewhere before it is.
  depends_on = [google_compute_subnetwork.proxies]
}
