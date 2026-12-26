# Several PartCAD servers on Compute Engine that are one to whoever uses them: a managed instance
# group behind a load balancer that keeps each user on the machine that is warm for them.
# docs/design/server.md, sections 13.1 and 14.1. The load balancer is in balancer.tf.

locals {
  iap    = contains(var.auth, "iap")
  token  = contains(var.auth, "token")
  public = var.exposure == "public"
  made   = var.network == null
  # What Google's health checks come from, and its external load balancers.
  google = ["35.191.0.0/16", "130.211.0.0/22"]
  # What an internal load balancer comes from: the proxies' own subnet.
  proxy_cidr = local.made ? "10.80.2.0/23" : var.network.proxy_cidr
  # What IAP's tunnel comes from: SSH, and nothing else, for nobody it did not let in.
  iap_tunnel = "35.235.240.0/20"

  network    = local.made ? google_compute_network.this[0].id : var.network.network
  subnetwork = local.made ? google_compute_subnetwork.this[0].id : var.network.subnetwork
  address    = local.public ? google_compute_global_address.this[0].address : google_compute_address.this[0].address
  # A load balancer adds its own address after the caller's.
  proxies = concat(local.public ? local.google : compact([local.proxy_cidr]), ["${local.address}/32"])

  # The secrets, by name: Google says the project of one that is said without.
  secrets = { for name, secret in { tokens = local.token ? var.tokens_secret : "", config = var.config_secret } : name => secret if secret != "" }

  config = merge(
    {
      listen = [{
        address               = module.boot.address
        tlsTerminatedUpstream = true
        auth                  = local.iap ? ["proxy.jwt"] : var.auth
        trustedProxies        = local.proxies
      }]
      serverNames = compact([var.domain, "localhost"])
      shutdown    = { grace = var.drain_seconds }
      # A load balancer ends a connection after a day, whatever is on it. The server does so before, between two requests.
      limits = { maxConnectionAge = 82800 }
    },
    length(var.warmup) > 0 ? { warmup = { workspaces = var.warmup, timeout = var.warmup_timeout } } : {},
    contains(var.auth, "oidc") ? { auth = { oidc = var.oidc } } : {},
    # The audience is the backend service's number, which each machine asks for as it starts.
    local.iap ? { auth = { proxy = { jwt = { preset = "iap", audiences = ["@IAP_AUDIENCE@"] } } } } : {},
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
  runs_once         = false
  state_device      = "readlink -f /dev/disk/by-id/google-partcad-state"
  log_options       = "--log-driver gcplogs --log-opt gcp-project=${var.project}"

  prepare = local.iap ? templatefile("${path.module}/../gcp-vm/iap-audience.sh.tftpl", {
    project = var.project
    backend = "${var.name}-server"
  }) : ""

  fleet = {
    fetch_tokens = join("", [for name, secret in local.secrets : templatefile("${path.module}/secret.sh.tftpl", { project = var.project, secret = secret }) if name == "tokens"])
    fetch_config = join("", [for name, secret in local.secrets : templatefile("${path.module}/secret.sh.tftpl", { project = var.project, secret = secret }) if name == "config"])
    # The group asks '/readyz' itself. And it tells nobody that they are to go: the load balancer
    # lets go of a machine for as long as 'drain_seconds', which is served as ever, and then the
    # machine is shut down.
    ready   = ""
    leaving = ""
    left    = ""
  }
}

module "cache" {
  source        = "../cache-gcs"
  count         = var.cache != null ? 1 : 0
  name          = var.name
  cache         = var.cache
  readers       = var.cache_readers
  project       = var.project
  location      = var.region
  server_member = google_service_account.this.member
  labels        = var.labels
}

# ---- who the machines are

resource "google_service_account" "this" {
  project      = var.project
  account_id   = "${var.name}-server"
  display_name = "PartCAD servers ${var.name}"
}

resource "google_project_iam_member" "logs" {
  project = var.project
  role    = "roles/logging.logWriter"
  member  = google_service_account.this.member
}

# What is in them, each machine reads itself, and Terraform does not.
resource "google_secret_manager_secret_iam_member" "read" {
  for_each  = local.secrets
  project   = var.project
  secret_id = each.value
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.this.member
}

resource "google_project_iam_custom_role" "backend" {
  count       = local.iap ? 1 : 0
  project     = var.project
  role_id     = "${replace(var.name, "-", "_")}_server_backend"
  title       = "PartCAD servers ${var.name}: their own backend service"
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
  count                   = local.made ? 1 : 0
  project                 = var.project
  name                    = var.name
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "this" {
  count                    = local.made ? 1 : 0
  project                  = var.project
  name                     = var.name
  region                   = var.region
  network                  = google_compute_network.this[0].id
  ip_cidr_range            = "10.80.0.0/24"
  private_ip_google_access = true
}

resource "google_compute_subnetwork" "proxies" {
  count         = local.made && !local.public ? 1 : 0
  project       = var.project
  name          = "${var.name}-proxies"
  region        = var.region
  network       = google_compute_network.this[0].id
  ip_cidr_range = local.proxy_cidr
  purpose       = "REGIONAL_MANAGED_PROXY"
  role          = "ACTIVE"
}

resource "google_compute_router" "this" {
  count   = local.made ? 1 : 0
  project = var.project
  name    = var.name
  region  = var.region
  network = google_compute_network.this[0].id
}

resource "google_compute_router_nat" "this" {
  count                              = local.made ? 1 : 0
  project                            = var.project
  name                               = var.name
  region                             = var.region
  router                             = google_compute_router.this[0].name
  nat_ip_allocate_option             = "AUTO_ONLY"
  source_subnetwork_ip_ranges_to_nat = "ALL_SUBNETWORKS_ALL_IP_RANGES"
}

# ---- who reaches them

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

resource "google_compute_firewall" "balancer" {
  project                 = var.project
  name                    = "${var.name}-load-balancer"
  network                 = local.network
  source_ranges           = concat(local.google, local.public ? [] : compact([local.proxy_cidr]))
  target_service_accounts = [google_service_account.this.email]
  allow {
    protocol = "tcp"
    ports    = ["8017"]
  }
}

# ---- the machines, each the same as the next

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
  # The sandboxes, the clones and the images: a cache, which goes with the machine. A group whose
  # machines keep their disks cannot grow and shrink by itself.
  disk {
    device_name  = "partcad-state"
    boot         = false
    auto_delete  = true
    disk_type    = "pd-balanced"
    disk_size_gb = var.state_disk_gb
  }
  network_interface {
    network    = local.network
    subnetwork = local.subnetwork
    # No address of its own: the load balancer is what has one.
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

  # A machine asks for its secrets as it starts.
  depends_on = [google_secret_manager_secret_iam_member.read]

  lifecycle {
    create_before_destroy = true
    precondition {
      condition     = try(module.boot.config.workspaces.fixed, false) && alltrue([for one in module.boot.config.workspaces.list : try(one.readOnly, false)])
      error_message = "'server_config' says otherwise of the workspaces. Several servers are one to whoever is sent to any of them while nobody adds a workspace to one ('fixed') or writes into one ('readOnly')."
    }
    precondition {
      condition     = var.domain != "" && (local.public || var.certificate != "")
      error_message = "This needs 'domain', and with exposure = \"private\" its 'certificate'."
    }
    precondition {
      condition     = local.public || length(var.allowed_cidrs) > 0
      error_message = "exposure = \"private\" needs 'allowed_cidrs': the ranges of the network that may reach it."
    }
    precondition {
      condition     = local.public || local.proxy_cidr != ""
      error_message = "An internal load balancer comes from a proxy-only subnet of the network: 'network.proxy_cidr' is its range."
    }
    precondition {
      condition     = !local.token || var.tokens_secret != ""
      error_message = "auth has 'token': make one with 'pc server token add default --file tokens', put that file into a secret of Secret Manager, and name that in 'tokens_secret'. A machine makes no token of its own, which no other would know."
    }
    precondition {
      condition     = !local.iap || (local.public && var.iap != null)
      error_message = "auth = [\"iap\"] needs exposure = \"public\", and 'iap' to say who is let through."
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

data "google_compute_zones" "this" {
  project = var.project
  region  = var.region
  status  = "UP"
}

# How many there are is the autoscaler's to say.
resource "google_compute_region_instance_group_manager" "this" {
  project            = var.project
  name               = var.name
  region             = var.region
  base_instance_name = var.name
  # Three, as Google would choose, and one that a rolling update can count on.
  distribution_policy_zones = slice(sort(data.google_compute_zones.this.names), 0, min(3, length(data.google_compute_zones.this.names)))

  version {
    instance_template = google_compute_instance_template.this.self_link_unique
  }
  named_port {
    name = "http"
    port = 8017
  }
  # Another release, or another configuration: new ones are ready before old ones are let go of.
  update_policy {
    type           = "PROACTIVE"
    minimal_action = "REPLACE"
    # As many at a time as there are zones, which is the least a group of a region takes.
    max_surge_fixed       = min(3, length(data.google_compute_zones.this.names))
    max_unavailable_fixed = 0
    replacement_method    = "SUBSTITUTE"
    # Nobody is moved for the sake of an even number.
    instance_redistribution_type = "NONE"
  }
  auto_healing_policies {
    health_check = google_compute_health_check.this.id
    # With the time it takes to install Docker and to pull the image.
    initial_delay_sec = min(3600, var.warmup_timeout + 900)
  }
}

resource "google_compute_region_autoscaler" "this" {
  project = var.project
  name    = var.name
  region  = var.region
  target  = google_compute_region_instance_group_manager.this.id

  autoscaling_policy {
    min_replicas = var.instances.min
    max_replicas = var.instances.max
    # What a new one does as it starts says nothing of how busy they are.
    cooldown_period = var.warmup_timeout
    cpu_utilization {
      target = 0.6
    }
  }
}

resource "google_compute_health_check" "this" {
  project             = var.project
  name                = var.name
  check_interval_sec  = 15
  timeout_sec         = 10
  unhealthy_threshold = 8
  http_health_check {
    port         = 8017
    request_path = "/readyz"
  }
}
