# Specification 39 of docs/design/server.md, and who reaches the server. Google Cloud and the
# cluster are mocked: nothing is made. What the chart makes of the values is server/tests'.

mock_provider "helm" {}

mock_provider "google" {
  mock_resource "google_compute_global_address" {
    defaults = {
      address = "203.0.113.10"
    }
  }
  mock_resource "google_service_account" {
    defaults = {
      name   = "projects/example/serviceAccounts/partcad-server@example.iam.gserviceaccount.com"
      email  = "partcad-server@example.iam.gserviceaccount.com"
      member = "serviceAccount:partcad-server@example.iam.gserviceaccount.com"
    }
  }
  mock_data "google_project" {
    defaults = {
      number = "123456789012"
    }
  }
  mock_data "google_compute_backend_service" {
    defaults = {
      generated_id = 987654321
    }
  }
}

variables {
  project      = "example"
  token_secret = { name = "partcad" }
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main" } }
  ]
}

run "nobody_reaches_it_but_in_the_cluster" {
  assert {
    condition     = length(google_compute_global_address.this) == 0 && !contains(keys(module.chart.values), "httpRoute") && !contains(keys(module.chart.values), "service")
    error_message = "there is a way in"
  }
  assert {
    condition     = length(module.chart.values.networkPolicy.from) == 0
    error_message = "the rest of the cluster is let in"
  }
  assert {
    condition     = strcontains(jsonencode(module.chart.values.networkPolicy.egress), "169.254.169.254/32") && length(google_service_account.this) == 0
    error_message = "a CAD script can be somebody to the cloud"
  }
  assert {
    condition     = module.chart.values.extraObjects[0].reclaimPolicy == "Retain" && module.chart.values.persistence.storageClass == "partcad-state"
    error_message = "the state goes with the server"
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
    condition     = module.chart.values.service.annotations["networking.gke.io/load-balancer-type"] == "Internal" && join(" ", module.chart.values.service.loadBalancerSourceRanges) == "10.0.0.0/8"
    error_message = "it is reached by others"
  }
  assert {
    condition     = module.chart.values.networkPolicy.from[0].ipBlock.cidr == "10.0.0.0/8" && module.chart.values.tls.existingSecret == "partcad-tls"
    error_message = "it is reached by nobody, or a token crosses in the clear"
  }
}

run "a_load_balancer_waits_as_long_as_there_is" {
  variables {
    exposure      = "public"
    domain        = "partcad.example.com"
    allowed_cidrs = ["198.51.100.0/24"]
  }
  assert {
    condition     = one([for object in module.chart.values.extraObjects : object.spec.default.timeoutSec if object.kind == "GCPBackendPolicy"]) == 86400
    error_message = "a tunnel would be cut before it has to be"
  }
  assert {
    condition     = one([for object in module.chart.values.extraObjects : object.spec.default.securityPolicy if object.kind == "GCPBackendPolicy"]) == google_compute_security_policy.this[0].name && length(google_compute_security_policy.this[0].rule) == 2
    error_message = "everybody is let through"
  }
  assert {
    condition     = join(" ", module.chart.values.trustedProxies) == "35.191.0.0/16 130.211.0.0/22 203.0.113.10/32"
    error_message = "every client would be one address"
  }
}

run "nobody_is_let_through_before_the_backend_is_named" {
  variables {
    exposure = "public"
    domain   = "partcad.example.com"
    auth     = ["iap"]
    iap      = { members = ["group:cad@example.com"], programmatic_clients = [] }
  }
  assert {
    condition     = module.chart.values.config.auth.proxy.jwt.audiences[0] == "/projects/123456789012/global/backendServices/0" && length(google_iap_web_backend_service_iam_binding.this) == 0
    error_message = "somebody is"
  }
  assert {
    condition     = one([for object in module.chart.values.extraObjects : object.spec.default.iap.enabled if object.kind == "GCPBackendPolicy"])
    error_message = "IAP is not there"
  }
}

run "iap_says_who_is_calling" {
  variables {
    exposure          = "public"
    domain            = "partcad.example.com"
    auth              = ["iap"]
    instance_identity = true
    iap = {
      members              = ["group:cad@example.com"]
      programmatic_clients = ["123.apps.googleusercontent.com"]
      backend_service      = "gkegw1-abcd-partcad-partcad-8017-efgh"
    }
    server_config = { roles = { editor = ["*"] } }
  }
  assert {
    condition     = module.chart.values.config.auth.proxy.jwt.audiences[0] == "/projects/123456789012/global/backendServices/987654321" && join(" ", module.chart.values.auth) == "proxy.jwt"
    error_message = "the server does not verify what IAP signs for it"
  }
  assert {
    condition     = google_iap_web_backend_service_iam_binding.this[0].members == toset(["group:cad@example.com"])
    error_message = "IAP lets others through"
  }
  assert {
    condition     = google_service_account_iam_member.this[0].member == "serviceAccount:example.svc.id.goog[partcad/partcad]"
    error_message = "another pod is the server to the cloud"
  }
}

run "the_cache_is_the_pod_s" {
  variables {
    cache         = { create = true, location = "europe-west4" }
    cache_readers = ["group:cad@example.com"]
  }
  assert {
    condition     = output.cache_url == module.chart.values.env.PC_CACHE_BUCKET && module.cache[0].made.private && length(module.cache[0].granted) == 2
    error_message = "the server is not told of a cache that is its own"
  }
  assert {
    condition     = module.chart.values.serviceAccount.annotations["iam.gke.io/gcp-service-account"] == google_service_account.this[0].email && module.chart.values.nodeSelector["iam.gke.io/gke-metadata-server-enabled"] == "true"
    error_message = "the pod is nobody, or can be the node"
  }
}

run "autopilot_takes_no_such_rule" {
  variables {
    cache     = { bucket = "acme-cad" }
    autopilot = true
  }
  assert {
    condition     = !contains(keys(module.chart.values), "nodeSelector") && module.cache[0].made == null
    error_message = "it would not be installed, or it is another cache"
  }
}

run "several_are_one" {
  variables {
    exposure  = "public"
    domain    = "cad.example.com"
    cache     = { bucket = "acme-cad" }
    replicas  = 3
    resources = { limits = { cpu = "15" } }
  }
  assert {
    condition     = module.chart.values.replicas == 3 && module.chart.values.config.workspaces.fixed && alltrue([for one in module.chart.values.config.workspaces.list : one.readOnly]) && module.chart.values.resources.limits.cpu == "15"
    error_message = "one of them could have what the others have not, or counts the cores of its node"
  }
  assert {
    condition     = [for one in module.chart.values.extraObjects : one.spec.default.sessionAffinity.type if one.kind == "GCPBackendPolicy"] == ["GENERATED_COOKIE"]
    error_message = "a user would be a stranger each time"
  }
  assert {
    condition     = one([for one in module.chart.values.extraObjects : one.spec.default.config.httpHealthCheck.requestPath if one.kind == "HealthCheckPolicy"]) == "/readyz"
    error_message = "one that is not warm yet is sent somebody"
  }
}
