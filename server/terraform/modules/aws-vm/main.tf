# A PartCAD server on one EC2 instance: Docker, the image, and a volume that outlives both.
# docs/design/server.md, sections 13 and 14.2.

locals {
  balanced = var.exposure != "none"
  made     = var.network == null
  tags     = merge(var.tags, { Name = var.name })
  cached   = var.cache != null

  vpc_id    = local.made ? module.network[0].vpc_id : var.network.vpc_id
  subnet_id = local.made ? module.network[0].subnet_ids[0] : var.network.subnet_id
  balancer_subnet_ids = (
    !local.balanced ? [] : local.made ? module.network[0].subnet_ids : var.network.load_balancer_subnet_ids
  )

  config = merge(
    {
      listen = [merge(
        {
          address               = module.boot.address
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
  partcad_env       = merge(concat(module.cache[*].env, [var.partcad_env])...)
  bind              = local.balanced ? "0.0.0.0" : "127.0.0.1"
  instance_identity = var.instance_identity
  server_identity   = local.cached
  state_device      = "readlink -f /dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_${replace(aws_ebs_volume.state.id, "-", "")}"
  runs_once         = true

  publish_token = contains(var.auth, "token") ? templatefile("${path.module}/publish-token.sh.tftpl", {
    secret = aws_secretsmanager_secret.token[0].arn
    region = data.aws_region.this.region
  }) : ""
}

module "cache" {
  source      = "../cache-s3"
  count       = local.cached ? 1 : 0
  name        = var.name
  cache       = var.cache
  readers     = var.cache_readers
  server_role = aws_iam_role.this.name
  tags        = var.tags
}

module "network" {
  source = "../aws-network"
  count  = local.made ? 1 : 0
  name   = var.name
  tags   = var.tags
}

module "balancer" {
  source                   = "../aws-balancer"
  count                    = local.balanced ? 1 : 0
  name                     = var.name
  public                   = var.exposure == "public"
  allowed_cidrs            = var.allowed_cidrs
  vpc_id                   = local.vpc_id
  subnet_ids               = local.balancer_subnet_ids
  server_security_group_id = aws_security_group.machine.id
  target_type              = "instance"
  domain                   = var.domain
  certificate_arn          = var.certificate_arn
  zone_id                  = var.zone_id
  load_balancer_jwt        = var.load_balancer_jwt
  tags                     = local.tags
}

data "aws_region" "this" {}

data "aws_partition" "this" {}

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
  referenced_security_group_id = module.balancer[0].security_group_id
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

resource "aws_lb_target_group_attachment" "this" {
  count            = local.balanced ? 1 : 0
  target_group_arn = module.balancer[0].target_group_arn
  target_id        = aws_instance.this.id
}
