# Several PartCAD servers on EC2 that are one to whoever uses them: an Auto Scaling group behind a
# load balancer that keeps each user on the machine that is warm for them.
# docs/design/server.md, sections 13.1 and 14.2.

locals {
  made   = var.network == null
  tags   = merge(var.tags, { Name = var.name })
  token  = contains(var.auth, "token")
  region = data.aws_region.this.region

  vpc_id              = local.made ? module.network[0].vpc_id : var.network.vpc_id
  subnet_ids          = local.made ? module.network[0].subnet_ids : var.network.subnet_ids
  balancer_subnet_ids = local.made ? module.network[0].subnet_ids : var.network.load_balancer_subnet_ids

  secrets = concat(data.aws_secretsmanager_secret.tokens[*].arn, data.aws_secretsmanager_secret.config[*].arn)

  # What the group waits for: a machine that says it is ready, and one that says it has finished.
  hooks = { ready = "${var.name}-ready", left = "${var.name}-left" }

  config = merge(
    {
      listen = [{
        address               = module.boot.address
        tlsTerminatedUpstream = true
        auth                  = var.auth
        # A load balancer's nodes have addresses of the subnets it is in.
        trustedProxies = [for subnet in data.aws_subnet.balancer : subnet.cidr_block]
      }]
      serverNames = compact([var.domain, "localhost"])
      shutdown    = { grace = var.drain_seconds }
    },
    length(var.warmup) > 0 ? { warmup = { workspaces = var.warmup, timeout = var.warmup_timeout } } : {},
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
  bind              = "0.0.0.0"
  instance_identity = var.instance_identity
  server_identity   = true
  runs_once         = true
  # Of the machine's own disks the one with this name: it is made with the machine.
  state_device = "readlink -e /dev/sdf || readlink -e /dev/xvdf"
  log_options  = "--log-driver awslogs --log-opt awslogs-region=${local.region} --log-opt awslogs-group=${aws_cloudwatch_log_group.this.name}"

  fleet = {
    fetch_tokens = join("", [for arn in data.aws_secretsmanager_secret.tokens[*].arn : templatefile("${path.module}/secret.sh.tftpl", { region = local.region, secret = arn })])
    fetch_config = join("", [for arn in data.aws_secretsmanager_secret.config[*].arn : templatefile("${path.module}/secret.sh.tftpl", { region = local.region, secret = arn })])
    ready        = templatefile("${path.module}/group.sh.tftpl", { region = local.region, group = var.name, hook = local.hooks.ready })
    leaving      = file("${path.module}/leaving.sh.tftpl")
    left         = templatefile("${path.module}/group.sh.tftpl", { region = local.region, group = var.name, hook = local.hooks.left })
  }
}

module "cache" {
  source      = "../cache-s3"
  count       = var.cache != null ? 1 : 0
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
  sticky                   = true
  drain_seconds            = var.drain_seconds
  health_path              = "/readyz"
  tags                     = local.tags
}

data "aws_region" "this" {}

data "aws_partition" "this" {}

data "aws_caller_identity" "this" {}

data "aws_subnet" "balancer" {
  count = local.made ? 2 : length(var.network.load_balancer_subnet_ids)
  id    = local.balancer_subnet_ids[count.index]
}

data "aws_ssm_parameter" "image" {
  name = "/aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64"
}

# Where the secrets are, and not what is in them: each machine reads that itself.
data "aws_secretsmanager_secret" "tokens" {
  count = local.token && var.tokens_secret != "" ? 1 : 0
  name  = var.tokens_secret
}

data "aws_secretsmanager_secret" "config" {
  count = var.config_secret != "" ? 1 : 0
  name  = var.config_secret
}

# ---- who the machines are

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

# Session Manager, for whoever looks after them: it asks for no inbound rule.
resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.this.name
  policy_arn = "arn:${data.aws_partition.this.partition}:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "this" {
  name_prefix = "${var.name}-server-"
  role        = aws_iam_role.this.name
  tags        = local.tags
}

resource "aws_iam_role_policy" "member" {
  name = "be-one-of-the-group"
  role = aws_iam_role.this.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [
        {
          Effect   = "Allow"
          Action   = ["autoscaling:CompleteLifecycleAction"]
          Resource = ["arn:${data.aws_partition.this.partition}:autoscaling:${local.region}:${data.aws_caller_identity.this.account_id}:autoScalingGroup:*:autoScalingGroupName/${var.name}"]
        },
        {
          Effect   = "Allow"
          Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
          Resource = ["${aws_cloudwatch_log_group.this.arn}:*"]
        },
      ],
      [for arn in local.secrets : {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = [arn]
      }],
    )
  })
}

resource "aws_cloudwatch_log_group" "this" {
  name              = "/partcad/${var.name}"
  retention_in_days = 30
  tags              = local.tags
}

# ---- who reaches them

resource "aws_security_group" "machine" {
  name_prefix = "${var.name}-server-"
  description = "The PartCAD servers ${var.name}: nobody reaches one but their load balancer"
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
  security_group_id            = aws_security_group.machine.id
  description                  = "Their load balancer"
  ip_protocol                  = "tcp"
  from_port                    = 8017
  to_port                      = 8017
  referenced_security_group_id = module.balancer.security_group_id
}

# ---- the machines, each the same as the next

resource "aws_launch_template" "this" {
  name_prefix            = "${var.name}-"
  image_id               = data.aws_ssm_parameter.image.insecure_value
  instance_type          = var.instance_type
  user_data              = base64encode(module.boot.script)
  update_default_version = true
  tags                   = local.tags

  iam_instance_profile {
    arn = aws_iam_instance_profile.this.arn
  }
  network_interfaces {
    # A way out, in the network made here, and no way in but the load balancer's.
    associate_public_ip_address = local.made
    security_groups             = [aws_security_group.machine.id]
    delete_on_termination       = true
  }
  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_type           = "gp3"
      volume_size           = 20
      encrypted             = "true"
      delete_on_termination = "true"
    }
  }
  # The sandboxes, the clones and the images: a cache, which goes with the machine.
  block_device_mappings {
    device_name = "/dev/sdf"
    ebs {
      volume_type           = "gp3"
      volume_size           = var.state_disk_gb
      encrypted             = "true"
      delete_on_termination = "true"
    }
  }
  metadata_options {
    http_endpoint = "enabled"
    http_tokens   = "required"
    # One hop is the machine itself, and a container on Docker's network is two away.
    http_put_response_hop_limit = var.instance_identity ? 2 : 1
  }
  tag_specifications {
    resource_type = "instance"
    tags          = local.tags
  }
  tag_specifications {
    resource_type = "volume"
    tags          = local.tags
  }

  lifecycle {
    create_before_destroy = true
    # A newer image of Amazon's is not a reason to replace them all.
    ignore_changes = [image_id]
    precondition {
      condition     = length(module.boot.script) <= 16384
      error_message = "What a machine starts with is over the 16 KB that EC2 takes: put some of 'server_config' into the PartCAD of the machines ('config_secret'), or have fewer workspaces."
    }
    precondition {
      condition     = try(module.boot.config.workspaces.fixed, false) && alltrue([for one in module.boot.config.workspaces.list : try(one.readOnly, false)])
      error_message = "'server_config' says otherwise of the workspaces. Several servers are one to whoever is sent to any of them while nobody adds a workspace to one ('fixed') or writes into one ('readOnly')."
    }
    precondition {
      condition     = var.domain != "" && var.certificate_arn != ""
      error_message = "This needs 'domain' and its 'certificate_arn'."
    }
    precondition {
      condition     = var.exposure != "private" || length(var.allowed_cidrs) > 0
      error_message = "exposure = \"private\" needs 'allowed_cidrs': the ranges of the network that may reach it."
    }
    precondition {
      condition     = !local.token || var.tokens_secret != ""
      error_message = "auth has 'token': make one with 'pc server token add default --file tokens', put that file into a secret of Secrets Manager, and name that in 'tokens_secret'. A machine makes no token of its own, which no other would know."
    }
    precondition {
      condition     = !contains(var.auth, "oidc") || length(var.oidc) > 0
      error_message = "auth has 'oidc', and 'oidc' names no issuer."
    }
    precondition {
      condition     = var.cache != null
      error_message = "This needs 'cache' ({ create = true }): without one every machine builds everything for itself, and what it built goes with it."
    }
    precondition {
      condition     = local.made || length(try(var.network.load_balancer_subnet_ids, [])) >= 2
      error_message = "A load balancer needs two subnets of different zones: 'network.load_balancer_subnet_ids'."
    }
  }
}

resource "aws_autoscaling_group" "this" {
  name                = var.name
  min_size            = var.instances.min
  max_size            = var.instances.max
  vpc_zone_identifier = local.subnet_ids
  target_group_arns   = [module.balancer.target_group_arn]
  # What the load balancer finds of a server, and not only of its machine.
  health_check_type         = "ELB"
  health_check_grace_period = 300
  default_instance_warmup   = 120
  # The first ones take as long as 'warmup' does, which nobody has to watch.
  wait_for_capacity_timeout = "0"

  launch_template {
    id      = aws_launch_template.this.id
    version = aws_launch_template.this.latest_version
  }

  # Not one of the group, and sent nobody, until it says that it is ready.
  initial_lifecycle_hook {
    name                 = local.hooks.ready
    lifecycle_transition = "autoscaling:EC2_INSTANCE_LAUNCHING"
    # With the time it takes to install Docker and to pull the image.
    heartbeat_timeout = var.warmup_timeout + 900
    default_result    = "ABANDON"
  }
  # Still there until its server says that it has finished.
  initial_lifecycle_hook {
    name                 = local.hooks.left
    lifecycle_transition = "autoscaling:EC2_INSTANCE_TERMINATING"
    heartbeat_timeout    = var.drain_seconds + 300
    default_result       = "CONTINUE"
  }

  # Another release, or another configuration: a new one is ready before an old one is told to go. Of two machines
  # as well, where 110 % is no whole one: "when [...] it is mathematically impossible to replace instances while
  # honoring both [...] bounds simultaneously, Auto Scaling launches a new instance before terminating an old one
  # (temporarily exceeding the desired capacity)" (RefreshPreferences, in the API reference of EC2 Auto Scaling).
  instance_refresh {
    strategy = "Rolling"
    preferences {
      min_healthy_percentage = 100
      max_healthy_percentage = 110
    }
  }

  dynamic "tag" {
    for_each = local.tags
    content {
      key                 = tag.key
      value               = tag.value
      propagate_at_launch = false
    }
  }

  # A machine asks for its secrets, and says that it is ready, as this role.
  depends_on = [aws_iam_role_policy.member, aws_iam_role_policy_attachment.session_manager, aws_vpc_security_group_egress_rule.machine]
}

resource "aws_autoscaling_policy" "busy" {
  name                   = "busy"
  autoscaling_group_name = aws_autoscaling_group.this.name
  policy_type            = "TargetTrackingScaling"

  target_tracking_configuration {
    predefined_metric_specification {
      predefined_metric_type = "ASGAverageCPUUtilization"
    }
    target_value = 60
  }
}
