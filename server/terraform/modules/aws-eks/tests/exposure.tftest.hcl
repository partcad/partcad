# Specification 39 of docs/design/server.md, and who reaches the server. AWS and the cluster are
# mocked: nothing is made. What the chart makes of the values is server/tests'.

mock_provider "helm" {}

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_region" {
    defaults = {
      region = "eu-central-1"
    }
  }
  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }
  mock_data "aws_subnet" {
    defaults = {
      cidr_block = "10.80.0.0/24"
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/partcad-server-1"
    }
  }
}

variables {
  cluster_name             = "cad"
  certificate_arn          = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
  load_balancer_subnet_ids = ["subnet-1", "subnet-2"]
  token_secret             = { name = "partcad" }
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main" } }
  ]
}

run "nobody_reaches_it_but_in_the_cluster" {
  assert {
    condition     = !contains(keys(module.chart.values), "ingress") && length(module.chart.values.networkPolicy.from) == 0
    error_message = "there is a way in"
  }
  assert {
    condition     = strcontains(jsonencode(module.chart.values.networkPolicy.egress), "169.254.169.254/32") && length(aws_iam_role.this) == 0
    error_message = "a CAD script can be somebody to the cloud"
  }
}

run "the_network_it_is_in_reaches_it" {
  variables {
    exposure      = "private"
    domain        = "partcad.corp.example.com"
    allowed_cidrs = ["10.0.0.0/8"]
  }
  assert {
    condition     = module.chart.values.ingress.annotations["alb.ingress.kubernetes.io/scheme"] == "internal" && module.chart.values.ingress.annotations["alb.ingress.kubernetes.io/inbound-cidrs"] == "10.0.0.0/8"
    error_message = "it is reached by others"
  }
}

run "a_load_balancer_waits_as_long_as_there_is" {
  variables {
    exposure          = "public"
    domain            = "partcad.example.com"
    instance_identity = true
  }
  assert {
    condition     = strcontains(module.chart.values.ingress.annotations["alb.ingress.kubernetes.io/load-balancer-attributes"], "idle_timeout.timeout_seconds=4000")
    error_message = "a tunnel would be cut before it has to be"
  }
  assert {
    condition     = module.chart.values.ingress.annotations["alb.ingress.kubernetes.io/listen-ports"] == "[{\"HTTPS\":443}]"
    error_message = "a credential would cross in the clear"
  }
  assert {
    condition     = join(" ", module.chart.values.trustedProxies) == "10.80.0.0/24 10.80.0.0/24" && module.chart.values.networkPolicy.from[0].ipBlock.cidr == "10.80.0.0/24"
    error_message = "every client would be one address, or none gets through"
  }
  assert {
    condition     = aws_eks_pod_identity_association.this[0].service_account == "partcad" && aws_eks_pod_identity_association.this[0].namespace == "partcad"
    error_message = "another pod is the server to the cloud"
  }
}

run "a_certificate_is_asked_for" {
  command = plan
  variables {
    exposure        = "public"
    domain          = "partcad.example.com"
    certificate_arn = ""
  }
  expect_failures = [data.aws_eks_cluster.this]
}

run "the_cache_is_the_pod_s" {
  variables {
    cache         = { create = true }
    cache_readers = ["arn:aws:iam::123456789012:role/cad"]
  }
  assert {
    condition     = output.cache_url == module.chart.values.env.PC_CACHE_BUCKET && module.cache[0].made.private && output.cache_reader_role != null
    error_message = "the server is not told of a cache that is its own"
  }
  assert {
    condition     = length(aws_eks_pod_identity_association.this) == 1 && strcontains(jsonencode(module.chart.values.networkPolicy.egress), "169.254.169.254/32")
    error_message = "the pod is nobody, or can be the node"
  }
}

run "several_are_one" {
  variables {
    exposure                 = "private"
    domain                   = "cad.example.com"
    allowed_cidrs            = ["10.0.0.0/8"]
    certificate_arn          = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
    load_balancer_subnet_ids = ["subnet-2", "subnet-3"]
    cache                    = { create = true }
    replicas                 = 3
    resources                = { limits = { cpu = "15" } }
  }
  assert {
    condition     = module.chart.values.replicas == 3 && module.chart.values.config.workspaces.fixed && alltrue([for one in module.chart.values.config.workspaces.list : one.readOnly]) && module.chart.values.resources.limits.cpu == "15"
    error_message = "one of them could have what the others have not, or counts the cores of its node"
  }
  assert {
    condition     = one([for value in [module.chart.values.ingress.annotations] : value["alb.ingress.kubernetes.io/healthcheck-path"]]) == "/readyz"
    error_message = "one that is not warm yet is sent somebody"
  }
}
