# What a module for a cluster does not install. The cluster is mocked: nothing is made.

mock_provider "helm" {}

variables {
  name               = "partcad"
  namespace          = "partcad"
  partcad_version    = "1.2.3"
  server_config      = {}
  partcad_env        = {}
  workspaces         = []
  auth               = ["token"]
  auth_config        = {}
  oidc               = []
  domain             = "partcad.example.com"
  exposure           = "private"
  allowed_cidrs      = ["10.0.0.0/8"]
  reached_from       = ["10.0.0.0/8"]
  trusted_proxies    = []
  token_secret       = { name = "partcad", key = "tokens" }
  tls_secret         = ""
  state_disk_gb      = 20
  storage_class      = "fast"
  storage            = { provisioner = "example.com", parameters = {} }
  runtime_class_name = ""
  instance_identity  = false
  values             = {}
  objects            = []
  chart_values       = {}
}

run "what_is_said_is_what_there_is" {
  assert {
    condition     = output.values.persistence.storageClass == "fast" && length(output.values.extraObjects) == 0
    error_message = "a storage class is made beside the one that was named"
  }
  assert {
    condition     = output.values.existingSecret.name == "partcad" && output.values.image.tag == "1.2.3"
    error_message = "the server is another, or has other tokens"
  }
}

run "a_token_is_somebody_s_to_make" {
  command = plan
  variables {
    token_secret = null
  }
  expect_failures = [helm_release.this]
}

run "what_one_built_the_others_have" {
  command = plan
  variables {
    replicas = 2
  }
  expect_failures = [helm_release.this]
}

run "a_name_is_asked_for" {
  command = plan
  variables {
    domain = ""
  }
  expect_failures = [helm_release.this]
}

run "a_private_one_says_for_whom" {
  command = plan
  variables {
    allowed_cidrs = []
  }
  expect_failures = [helm_release.this]
}

run "an_issuer_is_asked_for" {
  command = plan
  variables {
    auth = ["oidc"]
  }
  expect_failures = [helm_release.this]
}
