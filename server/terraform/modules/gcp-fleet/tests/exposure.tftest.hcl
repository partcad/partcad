# Specifications 37 to 39, 61, 62 and 70 of docs/design/server.md. Google Cloud is mocked: nothing is made.

mock_provider "google" {
  mock_resource "google_compute_global_address" {
    defaults = {
      address = "203.0.113.10"
    }
  }
  mock_resource "google_compute_address" {
    defaults = {
      address = "10.80.0.10"
    }
  }
  mock_resource "google_service_account" {
    defaults = {
      email  = "cad-server@example.iam.gserviceaccount.com"
      member = "serviceAccount:cad-server@example.iam.gserviceaccount.com"
    }
  }
  mock_resource "google_project_iam_custom_role" {
    defaults = {
      id = "projects/example/roles/cad_server_backend"
    }
  }
  mock_data "google_compute_zones" {
    defaults = {
      names = ["europe-west4-c", "europe-west4-a", "europe-west4-b"]
    }
  }
  mock_data "google_project" {
    defaults = {
      number = "123456789012"
    }
  }
}

variables {
  name          = "cad"
  project       = "example"
  region        = "europe-west4"
  domain        = "cad.example.com"
  certificate   = "projects/example/locations/europe-west4/certificates/cad"
  allowed_cidrs = ["10.0.0.0/8"]
  tokens_secret = "cad-tokens"
  cache         = { create = true }
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main", refresh = 300 } },
    { name = "gripper", git = { url = "https://github.com/example/gripper.git" } }
  ]
}

run "there_are_as_many_as_are_needed_and_each_is_the_same" {
  variables {
    instances = { min = 3, max = 12 }
    warmup    = ["robot"]
  }
  assert {
    condition     = one(google_compute_region_autoscaler.this.autoscaling_policy).min_replicas == 3 && one(google_compute_region_autoscaler.this.autoscaling_policy).max_replicas == 12 && one(one(google_compute_region_autoscaler.this.autoscaling_policy).cpu_utilization).target == 0.6
    error_message = "the group is not between the two, or does not grow with the work"
  }
  assert {
    condition     = module.boot.config.workspaces.fixed && alltrue([for one in module.boot.config.workspaces.list : one.readOnly]) && length(module.boot.config.workspaces.list) == 2
    error_message = "one of them could have what the others have not"
  }
  assert {
    condition     = join(" ", module.boot.config.warmup.workspaces) == "robot" && module.boot.config.warmup.timeout == 900 && one(google_compute_region_instance_group_manager.this.auto_healing_policies).initial_delay_sec == 1800
    error_message = "a new one is sent people it is not ready for, or taken away before it is"
  }
  assert {
    condition     = length(regexall("(?m)^ExecStart=/usr/bin/docker run .*--name partcad-server ", module.boot.script)) == 1
    error_message = "there is not one server on each"
  }
  assert {
    condition     = one(google_compute_region_instance_group_manager.this.update_policy).max_unavailable_fixed == 0 && one(google_compute_region_instance_group_manager.this.update_policy).max_surge_fixed == 3
    error_message = "one goes before there is another"
  }
  assert {
    condition     = length(google_compute_region_instance_group_manager.this.stateful_disk) == 0 && alltrue([for disk in google_compute_instance_template.this.disk : disk.auto_delete])
    error_message = "a disk outlives its machine, and the group cannot shrink"
  }
}

run "a_user_is_kept_where_they_were_and_a_machine_finishes" {
  assert {
    condition     = google_compute_region_backend_service.this[0].session_affinity == "STRONG_COOKIE_AFFINITY" && one(one(google_compute_region_backend_service.this[0].strong_session_affinity_cookie).ttl).seconds == 1209600 && google_compute_region_backend_service.this[0].timeout_sec == 86400
    error_message = "a user would be a stranger each time, or a tunnel cut before it has to be"
  }
  assert {
    condition     = google_compute_region_backend_service.this[0].connection_draining_timeout_sec == 900 && module.boot.config.shutdown.grace == 900 && module.boot.config.limits.maxConnectionAge < 86400
    error_message = "what is being served is cut"
  }
  assert {
    condition     = one(google_compute_health_check.this.http_health_check).request_path == "/readyz"
    error_message = "a machine that is not ready is sent people"
  }
}

run "nobody_reaches_one_but_by_the_load_balancer" {
  assert {
    condition     = google_compute_firewall.balancer.source_ranges == toset(["35.191.0.0/16", "130.211.0.0/22", "10.80.2.0/23"]) && google_compute_firewall.ssh.source_ranges == toset(["35.235.240.0/20"]) && length(google_compute_instance_template.this.network_interface[0].access_config) == 0
    error_message = "a machine is reached past the load balancer"
  }
  assert {
    condition     = length(google_compute_global_forwarding_rule.this) == 0 && google_compute_forwarding_rule.this[0].load_balancing_scheme == "INTERNAL_MANAGED" && google_compute_forwarding_rule.this[0].port_range == "443"
    error_message = "the internet reaches it, or it is reached in the clear"
  }
  assert {
    condition     = one(one(google_compute_region_security_policy_rule.allowed[0].match).config).src_ip_ranges == tolist(["10.0.0.0/8"]) && google_compute_region_security_policy_rule.nobody_else[0].action == "deny(403)" && google_compute_region_backend_service.this[0].security_policy == google_compute_region_security_policy.this[0].id
    error_message = "others are let through"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].trustedProxies) == "10.80.2.0/23 10.80.0.10/32"
    error_message = "every client would be one address"
  }
}

run "the_cache_is_every_machine_s" {
  variables {
    cache_readers = ["group:cad@example.com"]
  }
  assert {
    condition     = output.cache_url == module.boot.environment.PC_CACHE_BUCKET && module.cache[0].made.private && length(module.cache[0].granted) == 2
    error_message = "the servers are not told of a cache that is their own"
  }
}

run "the_internet_reaches_it" {
  variables {
    exposure      = "public"
    allowed_cidrs = []
  }
  assert {
    condition     = google_compute_backend_service.this[0].session_affinity == "STRONG_COOKIE_AFFINITY" && google_compute_backend_service.this[0].timeout_sec == 86400 && google_compute_backend_service.this[0].connection_draining_timeout_sec == 900
    error_message = "a user would be a stranger each time, or what is served is cut"
  }
  assert {
    condition     = length(google_compute_forwarding_rule.this) == 0 && google_compute_global_forwarding_rule.this[0].port_range == "443" && google_compute_firewall.balancer.source_ranges == toset(["35.191.0.0/16", "130.211.0.0/22"])
    error_message = "a machine is reached past the load balancer"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].trustedProxies) == "35.191.0.0/16 130.211.0.0/22 203.0.113.10/32"
    error_message = "every client would be one address"
  }
}

run "iap_says_who_is_calling" {
  variables {
    exposure      = "public"
    auth          = ["iap"]
    tokens_secret = ""
    config_secret = "cad-config"
    iap           = { members = ["group:cad@example.com"], programmatic_clients = ["1.apps.googleusercontent.com"] }
  }
  assert {
    condition     = one(google_compute_backend_service.this[0].iap).enabled && module.boot.config.auth.proxy.jwt.preset == "iap" && strcontains(module.boot.script, "backendServices/cad-server?fields=id")
    error_message = "nobody is asked, or the servers do not know by whom"
  }
  assert {
    condition     = keys(google_secret_manager_secret_iam_member.read) == ["config"] && strcontains(module.boot.script, "/etc/partcad/config.yaml:/home/pc/.partcad/config.yaml:ro")
    error_message = "a secret is asked for that there is not, or the one there is is not given to the servers"
  }
}

run "no_machine_makes_a_token" {
  command = plan
  variables {
    tokens_secret = ""
  }
  expect_failures = [google_compute_instance_template.this]
}

run "what_one_built_the_others_have" {
  command = plan
  variables {
    cache = null
  }
  expect_failures = [google_compute_instance_template.this]
}

run "a_private_one_has_a_certificate" {
  command = plan
  variables {
    certificate = ""
  }
  expect_failures = [google_compute_instance_template.this]
}

run "nobody_makes_one_of_them_another" {
  command = plan
  variables {
    server_config = { workspaces = { list = [{ name = "robot", directory = "/srv/robot" }] } }
  }
  expect_failures = [google_compute_instance_template.this]
}
