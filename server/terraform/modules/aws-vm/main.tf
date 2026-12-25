# A PartCAD server on one EC2 instance: Docker, the image, and a volume that outlives both.
# docs/design/server.md, sections 13 and 14.2.

locals {
  balanced = var.exposure != "none"
  made     = var.network == null
  tags     = merge(var.tags, { Name = var.name })

  vpc_id    = local.made ? aws_vpc.this[0].id : var.network.vpc_id
  subnet_id = local.made ? aws_subnet.this[0].id : var.network.subnet_id
  balancer_subnet_ids = (
    !local.balanced ? [] : local.made ? aws_subnet.this[*].id : var.network.load_balancer_subnet_ids
  )

  config = merge(
    {
      listen = [merge(
        {
          address               = "0.0.0.0:8017"
          tlsTerminatedUpstream = true
          auth                  = var.auth
        },
        # A load balancer's nodes have addresses of the subnets it is in.
        local.balanced ? { trustedProxies = [for subnet in data.aws_subnet.balancer : subnet.cidr_block] } : {},
      )]
      serverNames = compact([var.domain, "localhost"])
    },
    contains(var.auth, "oidc") ? { auth = { oidc = var.oidc } } : {},
  )
}

module "boot" {
  source            = "../vm-boot"
  partcad_version   = var.partcad_version
  config            = local.config
  server_config     = var.server_config
  workspaces        = var.workspaces
  partcad_env       = var.partcad_env
  bind              = local.balanced ? "0.0.0.0" : "127.0.0.1"
  instance_identity = var.instance_identity
  state_device      = "readlink -f /dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${replace(aws_ebs_volume.state.id, "-", "")}"
  runs_once         = true

  publish_token = contains(var.auth, "token") ? templatefile("${path.module}/publish-token.sh.tftpl", {
    secret = aws_secretsmanager_secret.token[0].arn
    region = data.aws_region.this.region
  }) : ""
}

data "aws_region" "this" {}

data "aws_partition" "this" {}

data "aws_availability_zones" "this" {
  count = local.made ? 1 : 0
  state = "available"
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

data "aws_subnet" "machine" {
  id = local.subnet_id
}

data "aws_subnet" "balancer" {
  count = local.balanced ? (local.made ? 2 : length(var.network.load_balancer_subnet_ids)) : 0
  id    = local.balancer_subnet_ids[count.index]
}

data "aws_ssm_parameter" "image" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

# ---- the network, where there is none to be in

resource "aws_vpc" "this" {
  count                = local.made ? 1 : 0
  cidr_block           = "10.80.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = local.tags
}

resource "aws_subnet" "this" {
  count             = local.made ? 2 : 0
  vpc_id            = aws_vpc.this[0].id
  cidr_block        = cidrsubnet(aws_vpc.this[0].cidr_block, 8, count.index)
  availability_zone = data.aws_availability_zones.this[0].names[count.index]
  tags              = local.tags
}

resource "aws_internet_gateway" "this" {
  count  = local.made ? 1 : 0
  vpc_id = aws_vpc.this[0].id
  tags   = local.tags
}

resource "aws_route_table" "this" {
  count  = local.made ? 1 : 0
  vpc_id = aws_vpc.this[0].id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.this[0].id
  }
  tags = local.tags
}

resource "aws_route_table_association" "this" {
  count          = local.made ? 2 : 0
  subnet_id      = aws_subnet.this[count.index].id
  route_table_id = aws_route_table.this[0].id
}

# ---- who the machine is

resource "aws_iam_role" "this" {
  name_prefix = "${var.name}-server-"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
  tags = local.tags
}

# Session Manager, which is the one way onto the machine: it asks for no inbound rule.
resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.this.name
  policy_arn = "arn:${data.aws_partition.this.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "this" {
  name_prefix = "${var.name}-server-"
  role        = aws_iam_role.this.name
  tags        = local.tags
}

# The secret is made empty: the machine puts the token into it, and Terraform never sees it.
resource "aws_secretsmanager_secret" "token" {
  count                   = contains(var.auth, "token") ? 1 : 0
  name_prefix             = "${var.name}-token-"
  description             = "The first token of the PartCAD server ${var.name}, put here by the server's machine"
  recovery_window_in_days = 7
  tags                    = local.tags
}

resource "aws_iam_role_policy" "token" {
  count = contains(var.auth, "token") ? 1 : 0
  name  = "put-the-token"
  role  = aws_iam_role.this.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "secretsmanager:PutSecretValue"
      Resource = aws_secretsmanager_secret.token[0].arn
    }]
  })
}

# ---- who reaches it

resource "aws_security_group" "machine" {
  name_prefix = "${var.name}-server-"
  description = "The PartCAD server ${var.name}: nobody reaches it but its load balancer, where it has one"
  vpc_id      = local.vpc_id
  tags        = local.tags

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "machine" {
  security_group_id = aws_security_group.machine.id
  description       = "Packages, sandboxes and repositories"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_ingress_rule" "machine" {
  count                        = local.balanced ? 1 : 0
  security_group_id            = aws_security_group.machine.id
  description                  = "Its load balancer"
  ip_protocol                  = "tcp"
  from_port                    = 8017
  to_port                      = 8017
  referenced_security_group_id = aws_security_group.balancer[0].id
}

resource "aws_security_group" "balancer" {
  count       = local.balanced ? 1 : 0
  name_prefix = "${var.name}-balancer-"
  description = "The load balancer of the PartCAD server ${var.name}"
  vpc_id      = local.vpc_id
  tags        = local.tags

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "balancer" {
  for_each = (
    local.balanced ? toset(length(var.allowed_cidrs) > 0 || var.exposure == "private" ? var.allowed_cidrs : ["0.0.0.0/0"]) : toset([])
  )
  security_group_id = aws_security_group.balancer[0].id
  description       = "HTTPS"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_egress_rule" "balancer" {
  count                        = local.balanced ? 1 : 0
  security_group_id            = aws_security_group.balancer[0].id
  description                  = "The server"
  ip_protocol                  = "tcp"
  from_port                    = 8017
  to_port                      = 8017
  referenced_security_group_id = aws_security_group.machine.id
}

# ---- the machine

resource "aws_ebs_volume" "state" {
  availability_zone = data.aws_subnet.machine.availability_zone
  size              = var.state_disk_gb
  type              = "gp3"
  encrypted         = true
  tags              = merge(local.tags, { Name = "${var.name}-state" })
}

resource "aws_volume_attachment" "state" {
  device_name = "/dev/sdf"
  volume_id   = aws_ebs_volume.state.id
  instance_id = aws_instance.this.id
  # The machine is stopped first where it is replaced, so that nothing is being written.
  stop_instance_before_detaching = true
}

resource "aws_instance" "this" {
  ami                         = data.aws_ssm_parameter.image.insecure_value
  instance_type               = var.instance_type
  subnet_id                   = local.subnet_id
  vpc_security_group_ids      = [aws_security_group.machine.id]
  iam_instance_profile        = aws_iam_instance_profile.this.name
  user_data                   = module.boot.script
  user_data_replace_on_change = true
  # A way out, in the network made here, and no way in: no rule lets anybody.
  associate_public_ip_address = local.made
  tags                        = local.tags

  root_block_device {
    volume_type = "gp3"
    volume_size = 20
    encrypted   = true
  }
  metadata_options {
    http_tokens = "required"
    # One hop is the machine itself, and a container is two away.
    http_put_response_hop_limit = var.instance_identity ? 2 : 1
  }

  lifecycle {
    # A newer image of Amazon's is not a reason to make another machine.
    ignore_changes = [ami]
    precondition {
      condition     = length(module.boot.script) <= 16384
      error_message = "What the machine starts with is over the 16 KB that EC2 takes: put some of 'server_config' or 'workspaces' into the server itself ('pc --remote <name> server workspace add')."
    }
    precondition {
      condition     = var.exposure == "none" || (var.domain != "" && var.certificate_arn != "")
      error_message = "exposure = \"${var.exposure}\" needs 'domain' and its 'certificate_arn'."
    }
    precondition {
      condition     = var.exposure != "private" || length(var.allowed_cidrs) > 0
      error_message = "exposure = \"private\" needs 'allowed_cidrs': the ranges of the network that may reach it."
    }
    precondition {
      condition     = !contains(var.auth, "oidc") || length(var.oidc) > 0
      error_message = "auth has 'oidc', and 'oidc' names no issuer."
    }
    precondition {
      condition     = var.exposure == "none" || local.made || length(try(var.network.load_balancer_subnet_ids, [])) >= 2
      error_message = "A load balancer needs two subnets of different zones: 'network.load_balancer_subnet_ids'."
    }
  }
}

# ---- the load balancer

resource "aws_lb" "this" {
  count              = local.balanced ? 1 : 0
  name               = var.name
  load_balancer_type = "application"
  internal           = var.exposure == "private"
  subnets            = local.balancer_subnet_ids
  security_groups    = [aws_security_group.balancer[0].id]
  # The most there is. The server's ping, every 20 s, is what keeps a tunnel from being idle.
  idle_timeout               = 4000
  drop_invalid_header_fields = true
  tags                       = local.tags
}

resource "aws_lb_target_group" "this" {
  count    = local.balanced ? 1 : 0
  name     = var.name
  vpc_id   = local.vpc_id
  port     = 8017
  protocol = "HTTP"
  # Longer than the server takes to finish what it is serving.
  deregistration_delay = 90
  health_check {
    path                = "/healthz"
    interval            = 15
    timeout             = 10
    unhealthy_threshold = 8
  }
  tags = local.tags
}

resource "aws_lb_target_group_attachment" "this" {
  count            = local.balanced ? 1 : 0
  target_group_arn = aws_lb_target_group.this[0].arn
  target_id        = aws_instance.this.id
}

resource "aws_lb_listener" "this" {
  count             = local.balanced ? 1 : 0
  load_balancer_arn = aws_lb.this[0].arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-Res-PQ-2025-09"
  certificate_arn   = var.certificate_arn

  dynamic "default_action" {
    for_each = var.load_balancer_jwt != null ? [var.load_balancer_jwt] : []
    content {
      type  = "jwt-validation"
      order = 1
      jwt_validation {
        issuer        = default_action.value.issuer
        jwks_endpoint = default_action.value.jwks_endpoint
      }
    }
  }
  default_action {
    type             = "forward"
    order            = var.load_balancer_jwt != null ? 2 : 1
    target_group_arn = aws_lb_target_group.this[0].arn
  }
  tags = local.tags
}

# What the server tells anybody, and asks nobody who they are for.
resource "aws_lb_listener_rule" "open" {
  count        = local.balanced && var.load_balancer_jwt != null ? 1 : 0
  listener_arn = aws_lb_listener.this[0].arn
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this[0].arn
  }
  condition {
    path_pattern {
      values = ["/healthz", "/readyz", "/v1/info", "/.well-known/oauth-protected-resource"]
    }
  }
  tags = local.tags
}

resource "aws_route53_record" "this" {
  count   = local.balanced && var.zone_id != "" ? 1 : 0
  zone_id = var.zone_id
  name    = var.domain
  type    = "A"
  alias {
    name                   = aws_lb.this[0].dns_name
    zone_id                = aws_lb.this[0].zone_id
    evaluate_target_health = false
  }
}
