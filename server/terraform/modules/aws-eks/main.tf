# A PartCAD server on an EKS cluster that is there. docs/design/server.md, sections 13 and 14.2.

locals {
  balanced = var.exposure != "none"
  # Whoever the pod is, every script in it is. The node stays out of its reach either way: who a
  # pod is is asked of an agent at another address.
  somebody = var.instance_identity || var.cache != null
  # Where the load balancer's nodes are, which is what the server and the pod's network see.
  balancers = [for subnet in data.aws_subnet.balancer : subnet.cidr_block]

  alb = "alb.ingress.kubernetes.io"

  values = merge(
    { serviceAccount = { name = var.name } },
    local.balanced ? {
      ingress = {
        enabled   = true
        className = var.ingress_class
        annotations = merge(
          {
            "${local.alb}/scheme"          = var.exposure == "public" ? "internet-facing" : "internal"
            "${local.alb}/subnets"         = join(",", var.load_balancer_subnet_ids)
            "${local.alb}/target-type"     = "ip"
            "${local.alb}/listen-ports"    = jsonencode([{ HTTPS = 443 }])
            "${local.alb}/certificate-arn" = var.certificate_arn
            "${local.alb}/ssl-policy"      = "ELBSecurityPolicy-TLS13-1-2-Res-PQ-2025-09"
            # Of several, the one that is not warm yet is sent nobody.
            "${local.alb}/healthcheck-path" = var.replicas > 1 ? "/readyz" : "/healthz"
            # The most there is. The server's ping, every 20 s, is what keeps a tunnel from being idle.
            "${local.alb}/load-balancer-attributes" = "idle_timeout.timeout_seconds=4000,routing.http.drop_invalid_header_fields.enabled=true"
            "${local.alb}/target-group-attributes"  = "deregistration_delay.timeout_seconds=90"
          },
          length(var.allowed_cidrs) > 0 ? { "${local.alb}/inbound-cidrs" = join(",", var.allowed_cidrs) } : {},
          length(var.tags) > 0 ? { "${local.alb}/tags" = join(",", [for key, value in var.tags : "${key}=${value}"]) } : {},
        )
      }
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
  auth               = var.auth
  auth_config        = {}
  oidc               = var.oidc
  domain             = var.domain
  exposure           = var.exposure
  allowed_cidrs      = var.allowed_cidrs
  reached_from       = local.balancers
  trusted_proxies    = local.balancers
  token_secret       = var.token_secret
  tls_secret         = local.balanced ? "" : var.tls_secret
  state_disk_gb      = var.state_disk_gb
  storage_class      = var.storage_class
  storage            = { provisioner = var.storage_provisioner, parameters = { type = "gp3", encrypted = "true" } }
  runtime_class_name = var.runtime_class_name
  replicas           = var.replicas
  resources          = var.resources
  cached             = var.cache != null
  instance_identity  = var.instance_identity
  values             = local.values
  objects            = []
  chart_values       = var.chart_values

  # The pod is given who it is as it starts.
  depends_on = [aws_eks_pod_identity_association.this]
}

module "cache" {
  source      = "../cache-s3"
  count       = var.cache != null ? 1 : 0
  name        = var.name
  cache       = var.cache
  readers     = var.cache_readers
  server_role = aws_iam_role.this[0].name
  tags        = var.tags
}

data "aws_eks_cluster" "this" {
  name = var.cluster_name

  lifecycle {
    postcondition {
      condition     = !local.balanced || (var.certificate_arn != "" && length(var.load_balancer_subnet_ids) >= 2)
      error_message = "exposure = \"${var.exposure}\" needs the 'certificate_arn' of 'domain', and two 'load_balancer_subnet_ids' of different zones."
    }
  }
}

data "aws_subnet" "balancer" {
  count = local.balanced ? length(var.load_balancer_subnet_ids) : 0
  id    = var.load_balancer_subnet_ids[count.index]
}

# ---- who the server is, where it is to be somebody

resource "aws_iam_role" "this" {
  count       = local.somebody ? 1 : 0
  name_prefix = "${var.name}-server-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Principal = { Service = "pods.eks.amazonaws.com" }
    }]
  })
  tags = var.tags
}

resource "aws_eks_pod_identity_association" "this" {
  count           = local.somebody ? 1 : 0
  cluster_name    = data.aws_eks_cluster.this.name
  namespace       = var.namespace
  service_account = var.name
  role_arn        = aws_iam_role.this[0].arn
  tags            = var.tags
}
