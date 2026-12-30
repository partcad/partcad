# A PartCAD server as one Fargate task, with its state on EFS. docs/design/server.md, sections 13
# and 14.2.
#
# There is no Docker here: a CAD script runs in a conda sandbox in the server's own container,
# KiCad and a plugin's own container do not run at all, and EFS is slow with the many small files
# of a sandbox. 'aws-vm' has none of these limits.

locals {
  made = var.network == null
  tags = merge(var.tags, { Name = var.name })
  # On EFS; or, of one of several, in the task's own file system, where its user may write.
  root = var.replicas > 1 ? "/home/pc/server" : "/var/lib/partcad"
  # Whoever the task is, every script in it is.
  somebody = var.instance_identity || var.cache != null

  vpc_id              = local.made ? module.network[0].vpc_id : var.network.vpc_id
  subnet_ids          = local.made ? module.network[0].subnet_ids : var.network.subnet_ids
  balancer_subnet_ids = local.made ? module.network[0].subnet_ids : var.network.load_balancer_subnet_ids

  tokens = contains(var.auth, "token")
  # Several, each with a state of its own: two servers in one directory are two that write into it.
  fleet = var.replicas > 1
  auth = merge(
    contains(var.auth, "oidc") ? { oidc = var.oidc } : {},
    local.tokens ? { token = { file = "/tmp/partcad/tokens" } } : {},
  )

  config = {
    listen = [{
      address               = "0.0.0.0:8017"
      tlsTerminatedUpstream = true
      auth                  = var.auth
      # A load balancer's nodes have addresses of the subnets it is in.
      trustedProxies = [for subnet in data.aws_subnet.balancer : subnet.cidr_block]
    }]
    serverNames = [var.domain, "localhost"]
    auth        = local.auth
  }

  grace = try(module.config.config.shutdown.grace, 30)

  # Fargate has nowhere to mount a file from: both are said in the environment, and are files
  # before the server is there. The tokens are hashes, and are the server's alone.
  start = <<-EOT
    set -eu
    umask 077
    mkdir -p /tmp/partcad
    echo "$PARTCAD_SERVER_YAML" | base64 -d >/tmp/partcad/server.yaml
    [ -z "$${PARTCAD_TOKENS:-}" ] || printf '%s\n' "$PARTCAD_TOKENS" >/tmp/partcad/tokens
    unset PARTCAD_SERVER_YAML PARTCAD_TOKENS
    exec partcad-json-rpc --http --config /tmp/partcad/server.yaml
  EOT
}

module "config" {
  source        = "../server-config"
  root          = local.root
  config        = local.config
  server_config = var.server_config
  workspaces    = var.workspaces
  fleet         = local.fleet
}

module "cache" {
  source      = "../cache-s3"
  count       = var.cache != null ? 1 : 0
  name        = var.name
  cache       = var.cache
  readers     = var.cache_readers
  server_role = aws_iam_role.task[0].name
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
  server_security_group_id = aws_security_group.task.id
  target_type              = "ip"
  domain                   = var.domain
  certificate_arn          = var.certificate_arn
  zone_id                  = var.zone_id
  load_balancer_jwt        = var.load_balancer_jwt
  sticky                   = local.fleet
  # Of several, the one that is not warm yet is sent nobody.
  health_path = local.fleet ? "/readyz" : "/healthz"
  tags        = local.tags
}

data "aws_region" "this" {}

data "aws_subnet" "balancer" {
  count = local.made ? 2 : length(var.network.load_balancer_subnet_ids)
  id    = local.balancer_subnet_ids[count.index]
}

# ---- who reaches it, and the file system

resource "aws_security_group" "task" {
  name_prefix = "${var.name}-task-"
  description = "The PartCAD server ${var.name}: nobody reaches it but its load balancer"
  vpc_id      = local.vpc_id
  tags        = local.tags

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_egress_rule" "task" {
  security_group_id = aws_security_group.task.id
  description       = "Packages, sandboxes and repositories"
  ip_protocol       = "-1"
  cidr_ipv4         = "0.0.0.0/0"
}

resource "aws_vpc_security_group_ingress_rule" "task" {
  security_group_id            = aws_security_group.task.id
  description                  = "Its load balancer"
  ip_protocol                  = "tcp"
  from_port                    = 8017
  to_port                      = 8017
  referenced_security_group_id = module.balancer.security_group_id
}

resource "aws_security_group" "state" {
  count       = local.fleet ? 0 : 1
  name_prefix = "${var.name}-state-"
  description = "The state of the PartCAD server ${var.name}"
  vpc_id      = local.vpc_id
  tags        = local.tags

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "state" {
  count                        = local.fleet ? 0 : 1
  security_group_id            = aws_security_group.state[0].id
  description                  = "The server"
  ip_protocol                  = "tcp"
  from_port                    = 2049
  to_port                      = 2049
  referenced_security_group_id = aws_security_group.task.id
}

resource "aws_efs_file_system" "state" {
  count           = local.fleet ? 0 : 1
  encrypted       = true
  throughput_mode = "elastic"
  tags            = merge(local.tags, { Name = "${var.name}-state" })
}

resource "aws_efs_mount_target" "state" {
  count           = local.fleet ? 0 : local.made ? 2 : length(var.network.subnet_ids)
  file_system_id  = aws_efs_file_system.state[0].id
  subnet_id       = local.subnet_ids[count.index]
  security_groups = [aws_security_group.state[0].id]
}

resource "aws_efs_access_point" "state" {
  count          = local.fleet ? 0 : 1
  file_system_id = aws_efs_file_system.state[0].id
  tags           = local.tags
  posix_user {
    uid = 1000
    gid = 1000
  }
  root_directory {
    path = "/partcad"
    creation_info {
      owner_uid   = 1000
      owner_gid   = 1000
      permissions = "0700"
    }
  }
}

# ---- who it is. The task's role is what a CAD script in it has as well, so it is given nothing but
#      the cache, where there is one.

data "aws_iam_policy_document" "tasks" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "task" {
  count              = local.somebody ? 1 : 0
  name_prefix        = "${var.name}-server-"
  assume_role_policy = data.aws_iam_policy_document.tasks.json
  tags               = local.tags
}

# What starts the task, and is not in it: it pulls the image, writes the log and reads the tokens.
resource "aws_iam_role" "execution" {
  name_prefix        = "${var.name}-execution-"
  assume_role_policy = data.aws_iam_policy_document.tasks.json
  tags               = local.tags
}

resource "aws_iam_role_policy" "execution" {
  name = "start-the-task"
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(
      [{
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${aws_cloudwatch_log_group.this.arn}:*"]
      }],
      [for arn in compact([var.token_secret_arn]) : {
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

# ---- the task

resource "aws_ecs_cluster" "this" {
  name = var.name
  tags = local.tags
}

resource "aws_ecs_task_definition" "this" {
  family                   = var.name
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.cpu
  memory                   = var.memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = one(aws_iam_role.task[*].arn)
  tags                     = local.tags

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }
  ephemeral_storage {
    size_in_gib = var.ephemeral_storage_gb
  }
  dynamic "volume" {
    for_each = local.fleet ? [] : ["state"]
    content {
      name = volume.value
      efs_volume_configuration {
        file_system_id     = aws_efs_file_system.state[0].id
        transit_encryption = "ENABLED"
        authorization_config {
          access_point_id = aws_efs_access_point.state[0].id
        }
      }
    }
  }

  container_definitions = jsonencode([{
    name      = "server"
    image     = "ghcr.io/partcad/partcad:${var.partcad_version}"
    essential = true
    user      = "1000:1000"
    command   = ["sh", "-c", local.start]
    environment = concat(
      [
        { name = "PARTCAD_SERVER_YAML", value = base64encode(yamlencode(module.config.config)) },
        { name = "PC_INTERNAL_STATE_DIR", value = "${local.root}/state" },
        { name = "MAMBA_ROOT_PREFIX", value = "${local.root}/state/conda" },
      ],
      [for name, value in merge(concat(module.cache[*].env, [var.partcad_env])...) : { name = name, value = value }],
    )
    secrets      = [for arn in compact([var.token_secret_arn]) : { name = "PARTCAD_TOKENS", valueFrom = arn } if local.tokens]
    portMappings = [{ containerPort = 8017, protocol = "tcp" }]
    mountPoints  = [for name in ["state"] : { sourceVolume = name, containerPath = local.root, readOnly = false } if !local.fleet]
    # A shell that waits for what it started, and no more of it than there has to be.
    linuxParameters = { initProcessEnabled = true, capabilities = { drop = ["ALL"] } }
    # The most Fargate waits. 'shutdown.grace' is held below it.
    stopTimeout = 120
    healthCheck = {
      command     = ["CMD", "curl", "--fail", "--silent", "--output", "/dev/null", "http://127.0.0.1:8017/healthz"]
      interval    = 30
      timeout     = 10
      retries     = 6
      startPeriod = 60
    }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.this.name
        "awslogs-region"        = data.aws_region.this.region
        "awslogs-stream-prefix" = "server"
      }
    }
  }])

  lifecycle {
    precondition {
      condition     = var.domain != ""
      error_message = "This needs 'domain': the server refuses a request for a name it does not know itself by."
    }
    precondition {
      condition     = var.exposure != "private" || length(var.allowed_cidrs) > 0
      error_message = "exposure = \"private\" needs 'allowed_cidrs': the ranges of the network that may reach it."
    }
    precondition {
      condition     = !local.tokens || var.token_secret_arn != ""
      error_message = "auth has 'token': make one with 'pc server token add default --file tokens', put that file into a secret of Secrets Manager, and name that in 'token_secret_arn'. The server would otherwise say its first token in its log."
    }
    precondition {
      condition     = !contains(var.auth, "oidc") || length(var.oidc) > 0
      error_message = "auth has 'oidc', and 'oidc' names no issuer."
    }
    precondition {
      condition     = !local.fleet || var.cache != null
      error_message = "'replicas' is more than one, which needs 'cache': without one each builds everything for itself."
    }
    precondition {
      condition     = local.grace <= 90
      error_message = "Fargate stops a task 120 s after it is told to, and the server has 30 s of those to let go of what still runs in: 'shutdown.grace' is 90 at most."
    }
    precondition {
      condition     = local.made || length(try(var.network.load_balancer_subnet_ids, [])) >= 2
      error_message = "A load balancer needs two subnets of different zones: 'network.load_balancer_subnet_ids'."
    }
  }
}

resource "aws_ecs_service" "this" {
  name            = var.name
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.this.arn
  launch_type     = "FARGATE"
  desired_count   = var.replicas
  # One, whose state is its own, is stopped before there is a new one; of several a new one is there first.
  deployment_maximum_percent         = local.fleet ? 200 : 100
  deployment_minimum_healthy_percent = local.fleet ? 100 : 0
  # What a server may take to be warm, and then what one takes to start.
  health_check_grace_period_seconds = local.fleet ? 1200 : 300
  # A shell in the task is not what this is for, and would need a role a CAD script has too.
  enable_execute_command = false
  propagate_tags         = "SERVICE"
  tags                   = local.tags

  network_configuration {
    subnets          = local.subnet_ids
    security_groups  = [aws_security_group.task.id]
    assign_public_ip = local.made
  }
  load_balancer {
    target_group_arn = module.balancer.target_group_arn
    container_name   = "server"
    container_port   = 8017
  }

  depends_on = [aws_efs_mount_target.state, aws_iam_role_policy.execution, aws_vpc_security_group_ingress_rule.state]
}
