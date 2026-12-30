# A PartCAD server on one Compute Engine machine: Docker, the image, and a disk that outlives
# both. docs/design/server.md, sections 13 and 14.1.

locals {
  region = regex("^(.+)-[a-z]$", var.zone)[0]
  iap    = contains(var.auth, "iap")
  public = var.exposure == "public"
  cached = var.cache != null
  # What Google's load balancers and health checks come from.
  balancers = ["35.191.0.0/16", "130.211.0.0/22"]
  # What IAP's tunnel comes from: SSH, and nothing else, for nobody it did not let in.
  iap_tunnel = "35.235.240.0/20"

  network    = var.network != null ? var.network.network : google_compute_network.this[0].id
  subnetwork = var.network != null ? var.network.subnetwork : google_compute_subnetwork.this[0].id

  # The load balancer adds its own address after the caller's.
  proxies = local.public ? concat(local.balancers, ["${google_compute_global_address.this[0].address}/32"]) : [module.boot.beside]

  config = merge(
    {
      listen = [merge(
        {
          address               = module.boot.address
          tlsTerminatedUpstream = true
          auth                  = local.iap ? ["proxy.jwt"] : var.auth
        },
        var.exposure == "none" ? {} : { trustedProxies = local.proxies },
      )]
      serverNames = compact([var.domain, "localhost"])
    },
    contains(var.auth, "oidc") ? { auth = { oidc = var.oidc } } : {},
    # The audience is the backend service's number, which the machine asks for as it starts: the
    # backend is made of the machine, so that the machine cannot be made of the backend.
    local.iap ? { auth = { proxy = { jwt = { preset = "iap", audiences = ["@IAP_AUDIENCE@"] } } } } : {},
    # Without a configuration of roles the token 'default' is an administrator's; an identity
    # is nobody until it is named.
  )
}

module "boot" {
  source            = "../vm-boot"
  partcad_version   = var.partcad_version
  config            = local.config
  server_config     = var.server_config
  workspaces        = var.workspaces
  partcad_env       = merge(concat(module.cache[*].env, [var.partcad_env])...)
  bind              = local.public ? "0.0.0.0" : "127.0.0.1"
  caddy             = var.exposure == "private" ? "internal" : ""
  domain            = var.domain
  instance_identity = var.instance_identity
  server_identity   = local.cached
  runs_once         = false
  state_device      = "readlink -f /dev/disk/by-id/google-partcad-state"

  publish_token = contains(var.auth, "token") ? templatefile("${path.module}/publish-token.sh.tftpl", {
    secret = google_secret_manager_secret.token[0].id
  }) : ""

  prepare = local.iap ? templatefile("${path.module}/iap-audience.sh.tftpl", {
    project = var.project
    backend = "${var.name}-server"
  }) : ""
}

module "cache" {
  source        = "../cache-gcs"
  count         = local.cached ? 1 : 0
  name          = var.name
  cache         = var.cache
  readers       = var.cache_readers
  project       = var.project
  location      = local.region
  server_member = google_service_account.this.member
  labels        = var.labels
}

# ---- who the machine is

resource "google_service_account" "this" {
  project      = var.project
  account_id   = "${var.name}-server"
  display_name = "PartCAD server ${var.name}"
}

resource "google_project_iam_member" "logs" {
  project = var.project
  role    = "roles/logging.logWriter"
  member  = google_service_account.this.member
}

# The secret is made empty: the machine puts the token into it, and Terraform never sees it.
resource "google_secret_manager_secret" "token" {
  count     = contains(var.auth, "token") ? 1 : 0
  project   = var.project
  secret_id = "${var.name}-token"
  labels    = var.labels
  replication {
    auto {}
  }
}

resource "google_secret_manager_secret_iam_member" "token" {
  count     = contains(var.auth, "token") ? 1 : 0
  project   = var.project
  secret_id = google_secret_manager_secret.token[0].secret_id
  role      = "roles/secretmanager.secretVersionAdder"
  member    = google_service_account.this.member
}

resource "google_project_iam_custom_role" "backend" {
  count       = local.iap ? 1 : 0
  project     = var.project
  role_id     = "${replace(var.name, "-", "_")}_server_backend"
  title       = "PartCAD server ${var.name}: its own backend service"
  permissions = ["compute.backendServices.get"]
}

resource "google_project_iam_member" "backend" {
  count   = local.iap ? 1 : 0
  project = var.project
  role    = google_project_iam_custom_role.backend[0].id
  member  = google_service_account.this.member
}

# ---- the network, where there is none to be in

resource "google_compute_network" "this" {
  count                   = var.network == null ? 1 : 0
  project                 = var.project
  name                    = var.name
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "this" {
  count                    = var.network == null ? 1 : 0
  project                  = var.project
  name                     = var.name
  region                   = local.region
  network                  = google_compute_network.this[0].id
  ip_cidr_range            = "10.80.0.0/24"
  private_ip_google_access = true
}

resource "google_compute_router" "this" {
  count   = var.network == null ? 1 : 0
  project = var.project
  name    = var.name
  region  = local.region
  network = google_compute_network.this[0].id
}

resource "google_compute_router_nat" "this" {
  count                              = var.network == null ? 1 : 0
  project                            = var.project
  name                               = var.name
  region                             = local.region
  router                             = google_compute_router.this[0].name
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"
}

# ---- who reaches it

resource "google_compute_firewall" "ssh" {
  project                 = var.project
  name                    = "${var.name}-ssh-by-iap"
  network                 = local.network
  source_ranges           = [local.iap_tunnel]
  target_service_accounts = [google_service_account.this.email]
  allow {
    protocol = "tcp"
    ports    = ["22"]
  }
}

resource "google_compute_firewall" "private" {
  count                   = var.exposure == "private" ? 1 : 0
  project                 = var.project
  name                    = "${var.name}-https"
  network                 = local.network
  source_ranges           = var.allowed_cidrs
  target_service_accounts = [google_service_account.this.email]
  allow {
    protocol = "tcp"
    ports    = ["443"]
  }
}

resource "google_compute_firewall" "balancer" {
  count                   = local.public ? 1 : 0
  project                 = var.project
  name                    = "${var.name}-load-balancer"
  network                 = local.network
  source_ranges           = local.balancers
  target_service_accounts = [google_service_account.this.email]
  allow {
    protocol = "tcp"
    ports    = ["8017"]
  }
}

# ---- the machine

resource "google_compute_disk" "state" {
  project = var.project
  name    = "${var.name}-state"
  zone    = var.zone
  type    = "pd-balanced"
  size    = var.state_disk_gb
  labels  = var.labels
}

resource "google_compute_instance_template" "this" {
  project      = var.project
  name_prefix  = "${var.name}-"
  machine_type = var.machine_type
  labels       = var.labels

  disk {
    source_image = "debian-cloud/debian-12"
    boot         = true
    auto_delete  = true
    disk_size_gb = 20
  }
  disk {
    source      = google_compute_disk.state.name
    device_name = "partcad-state"
    boot        = false
    auto_delete = false
  }
  network_interface {
    network    = local.network
    subnetwork = local.subnetwork
    # No address of its own, whatever the exposure: the load balancer is what has one.
  }
  service_account {
    email  = google_service_account.this.email
    scopes = ["cloud-platform"]
  }
  shielded_instance_config {
    enable_secure_boot = true
  }
  metadata = {
    enable-oslogin         = "TRUE"
    block-project-ssh-keys = "TRUE"
    startup-script         = module.boot.script
  }

  lifecycle {
    create_before_destroy = true
    precondition {
      condition     = var.exposure == "none" || var.domain != ""
      error_message = "exposure = \"${var.exposure}\" needs 'domain': the server refuses a request for a name it does not know itself by."
    }
    precondition {
      condition     = var.exposure != "private" || length(var.allowed_cidrs) > 0
      error_message = "exposure = \"private\" needs 'allowed_cidrs': the ranges of the network that may reach it."
    }
    precondition {
      condition     = !local.iap || (local.public && var.iap != null)
      error_message = "auth = [\"iap\"] is of a load balancer: it needs exposure = \"public\", and 'iap' to say who is let through."
    }
    precondition {
      condition     = !contains(var.auth, "oidc") || length(var.oidc) > 0
      error_message = "auth has 'oidc', and 'oidc' names no issuer."
    }
  }
}

# A group of one: a machine that is gone, or no longer answers, is made again and given the disk.
resource "google_compute_instance_group_manager" "this" {
  project            = var.project
  name               = var.name
  zone               = var.zone
  base_instance_name = var.name
  target_size        = 1

  version {
    instance_template = google_compute_instance_template.this.self_link_unique
  }
  named_port {
    name = "http"
    port = 8017
  }
  update_policy {
    type           = "PROACTIVE"
    minimal_action = "REPLACE"
    # The disk is one machine's at a time.
    max_surge_fixed       = 0
    max_unavailable_fixed = 1
    replacement_method    = "RECREATE"
  }
  dynamic "auto_healing_policies" {
    for_each = local.public ? [1] : []
    content {
      health_check = google_compute_health_check.this[0].id
      # The first start installs Docker and pulls the image.
      initial_delay_sec = 900
    }
  }
}

# ---- the load balancer

resource "google_compute_health_check" "this" {
  count               = local.public ? 1 : 0
  project             = var.project
  name                = var.name
  check_interval_sec  = 15
  timeout_sec         = 10
  unhealthy_threshold = 8
  http_health_check {
    port         = 8017
    request_path = "/healthz"
  }
}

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

resource "google_compute_backend_service" "this" {
  count                 = local.public ? 1 : 0
  project               = var.project
  name                  = "${var.name}-server"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTP"
  port_name             = "http"
  health_checks         = [google_compute_health_check.this[0].id]
  security_policy       = try(google_compute_security_policy.this[0].id, null)
  # A tunnel is one response for as long as it is open, and this bounds it whole. The most there is.
  timeout_sec                     = 86400
  connection_draining_timeout_sec = 60
  backend {
    group           = google_compute_instance_group_manager.this.instance_group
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
