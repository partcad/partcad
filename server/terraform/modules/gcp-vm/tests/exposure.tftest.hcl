# Specifications 37 to 39 of docs/design/server.md. Google Cloud is mocked: nothing is made.

mock_provider "google" {
  mock_resource "google_compute_global_address" {
    defaults = {
      address = "203.0.113.10"
    }
  }
  mock_resource "google_service_account" {
    defaults = {
      email  = "partcad-server@example.iam.gserviceaccount.com"
      member = "serviceAccount:partcad-server@example.iam.gserviceaccount.com"
    }
  }
  mock_resource "google_project_iam_custom_role" {
    defaults = {
      id = "projects/example/roles/partcad_server_backend"
    }
  }
  mock_data "google_project" {
    defaults = {
      number = "123456789012"
    }
  }
}

variables {
  project = "example"
  zone    = "europe-west4-a"
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main" } }
  ]
}

run "nobody_reaches_it_but_by_ssh" {
  assert {
    condition     = google_compute_firewall.ssh.source_ranges == toset(["35.235.240.0/20"]) && one(google_compute_firewall.ssh.allow).ports == tolist(["22"])
    error_message = "SSH is for IAP's tunnel alone"
  }
  assert {
    condition     = length(google_compute_firewall.private) + length(google_compute_firewall.balancer) == 0
    error_message = "there is another way in"
  }
  assert {
    condition     = length(google_compute_global_address.this) + length(google_compute_global_forwarding_rule.this) == 0
    error_message = "there is an address"
  }
  assert {
    condition     = length(google_compute_instance_template.this.network_interface[0].access_config) == 0
    error_message = "the machine has an address of its own"
  }
  assert {
    condition     = strcontains(module.boot.script, "--publish 127.0.0.1:8017:8017")
    error_message = "the port is not published on the machine's loopback alone"
  }
  assert {
    condition     = google_compute_instance_group_manager.this.target_size == 1 && one(google_compute_instance_group_manager.this.update_policy).max_surge_fixed == 0
    error_message = "there could be two servers"
  }
  assert {
    condition     = one([for disk in google_compute_instance_template.this.disk : disk if disk.device_name == "partcad-state"]).auto_delete == false
    error_message = "the state goes with the machine"
  }
}

run "the_network_it_is_in_reaches_it" {
  variables {
    exposure      = "private"
    domain        = "partcad.corp.example.com"
    allowed_cidrs = ["10.0.0.0/8"]
    network = {
      network    = "projects/example/global/networks/corp"
      subnetwork = "projects/example/regions/europe-west4/subnetworks/cad"
    }
  }
  assert {
    condition     = google_compute_firewall.private[0].source_ranges == toset(["10.0.0.0/8"]) && one(google_compute_firewall.private[0].allow).ports == tolist(["443"])
    error_message = "it is reached by others, or not by TLS"
  }
  assert {
    condition     = length(google_compute_network.this) == 0 && google_compute_firewall.private[0].network == "projects/example/global/networks/corp"
    error_message = "it is not in the network that was named"
  }
  assert {
    condition     = strcontains(module.boot.script, "partcad-caddy") && length(google_compute_global_address.this) == 0
    error_message = "nothing serves TLS, or there is an address"
  }
}

run "a_load_balancer_waits_as_long_as_there_is" {
  variables {
    exposure = "public"
    domain   = "partcad.example.com"
  }
  assert {
    condition     = google_compute_backend_service.this[0].timeout_sec == 86400
    error_message = "a tunnel would be cut before it has to be"
  }
  assert {
    condition     = google_compute_firewall.balancer[0].source_ranges == toset(["35.191.0.0/16", "130.211.0.0/22"])
    error_message = "the machine is reached past the load balancer"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].trustedProxies) == "35.191.0.0/16 130.211.0.0/22 203.0.113.10/32"
    error_message = "every client would be one address"
  }
  assert {
    condition     = join(" ", module.boot.config.serverNames) == "partcad.example.com localhost"
    error_message = "the server does not know its name"
  }
  assert {
    condition     = one(google_compute_backend_service.this[0].iap).enabled == false && length(google_compute_security_policy.this) == 0
    error_message = "there is something nobody asked for"
  }
}

run "the_addresses_that_are_let_through" {
  variables {
    exposure      = "public"
    domain        = "partcad.example.com"
    allowed_cidrs = [for n in range(12) : "198.51.100.${n}/32"]
  }
  assert {
    condition     = length(google_compute_security_policy.this[0].rule) == 3 && length([for rule in google_compute_security_policy.this[0].rule : rule if rule.action == "deny(403)"]) == 1
    error_message = "everybody is let through"
  }
}

run "iap_says_who_is_calling" {
  variables {
    exposure = "public"
    domain   = "partcad.example.com"
    auth     = ["iap"]
    iap = {
      members              = ["group:cad@example.com"]
      programmatic_clients = ["123.apps.googleusercontent.com"]
    }
    server_config = {
      roles = { editor = ["*"] }
    }
  }
  assert {
    condition     = one(google_compute_backend_service.this[0].iap).enabled && google_iap_web_backend_service_iam_binding.this[0].members == toset(["group:cad@example.com"])
    error_message = "IAP is not there, or lets others through"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].auth) == "proxy.jwt" && module.boot.config.auth.proxy.jwt.preset == "iap"
    error_message = "the server does not verify what IAP signs"
  }
  assert {
    condition     = strcontains(module.boot.script, "@IAP_AUDIENCE@|/projects/") && length(google_secret_manager_secret.token) == 0
    error_message = "the audience is nobody's, or there is a token nobody asked for"
  }
}

run "a_name_is_asked_for" {
  command = plan
  variables {
    exposure = "public"
  }
  expect_failures = [google_compute_instance_template.this]
}

run "iap_is_a_load_balancer_s" {
  command = plan
  variables {
    auth = ["iap"]
    iap  = { members = [], programmatic_clients = [] }
  }
  expect_failures = [google_compute_instance_template.this]
}

run "no_credential_goes_into_the_state" {
  command = plan
  variables {
    partcad_env = { PC_REMOTE_SANDBOX_TOKEN = "x" }
  }
  expect_failures = [var.partcad_env]
}

run "the_cache_is_the_server_s_and_no_script_s" {
  variables {
    cache         = { create = true }
    cache_readers = ["group:cad@example.com"]
  }
  assert {
    condition     = output.cache_url == module.boot.environment.PC_CACHE_BUCKET && module.cache[0].made.private && length(module.cache[0].granted) == 2
    error_message = "the server is not told of a cache that is its own"
  }
  assert {
    condition     = strcontains(module.boot.script, " --network host ") && !strcontains(module.boot.script, "--publish") && module.boot.config.listen[0].address == "127.0.0.1:8017"
    error_message = "the server is not somebody, or is reached past the machine's loopback"
  }
  assert {
    condition     = strcontains(module.boot.script, "ExecStartPre=/usr/local/sbin/partcad-no-identity")
    error_message = "a CAD script can be the machine"
  }
}

run "caddy_is_believed_beside_a_server_with_a_cache" {
  variables {
    exposure      = "private"
    domain        = "partcad.corp.example.com"
    allowed_cidrs = ["10.0.0.0/8"]
    cache         = { bucket = "acme-cad", prefix = "cad/" }
  }
  assert {
    condition     = module.boot.config.listen[0].trustedProxies == ["127.0.0.1/32"] && module.boot.config.listen[0].address == "127.0.0.1:8017"
    error_message = "every client would be one address, or the server is reached past Caddy"
  }
  assert {
    condition     = module.cache[0].made == null && strcontains(output.cache_url, "/cad/")
    error_message = "it is another cache"
  }
}
