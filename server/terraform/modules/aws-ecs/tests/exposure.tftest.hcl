# Specifications 38 and 39 of docs/design/server.md. AWS is mocked: nothing is made.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }
  mock_data "aws_availability_zones" {
    defaults = {
      names = ["eu-central-1a", "eu-central-1b"]
    }
  }
  mock_data "aws_region" {
    defaults = {
      region = "eu-central-1"
    }
  }
  mock_data "aws_subnet" {
    defaults = {
      cidr_block = "10.80.0.0/24"
    }
  }
  mock_data "aws_iam_policy_document" {
    defaults = {
      json = "{}"
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      id  = "partcad-1"
      arn = "arn:aws:iam::123456789012:role/partcad-1"
    }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = {
      arn = "arn:aws:logs:eu-central-1:123456789012:log-group:/partcad/partcad"
    }
  }
  mock_resource "aws_ecs_cluster" {
    defaults = {
      id = "arn:aws:ecs:eu-central-1:123456789012:cluster/partcad"
    }
  }
  mock_resource "aws_ecs_task_definition" {
    defaults = {
      arn = "arn:aws:ecs:eu-central-1:123456789012:task-definition/partcad:1"
    }
  }
  mock_resource "aws_lb" {
    defaults = {
      arn = "arn:aws:elasticloadbalancing:eu-central-1:123456789012:loadbalancer/app/partcad/1"
    }
  }
  mock_resource "aws_lb_target_group" {
    defaults = {
      arn = "arn:aws:elasticloadbalancing:eu-central-1:123456789012:targetgroup/partcad/1"
    }
  }
  mock_resource "aws_lb_listener" {
    defaults = {
      arn = "arn:aws:elasticloadbalancing:eu-central-1:123456789012:listener/app/partcad/1/2"
    }
  }
}

variables {
  domain           = "partcad.example.com"
  certificate_arn  = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
  token_secret_arn = "arn:aws:secretsmanager:eu-central-1:123456789012:secret:partcad-tokens-1"
  allowed_cidrs    = ["10.0.0.0/8"]
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main" } }
  ]
}

run "the_network_it_is_in_reaches_it" {
  variables {
    network = {
      vpc_id                   = "vpc-1"
      subnet_ids               = ["subnet-1", "subnet-2"]
      load_balancer_subnet_ids = ["subnet-3", "subnet-4"]
    }
  }
  assert {
    condition     = module.balancer.made.internal && module.balancer.made.allowed == "10.0.0.0/8"
    error_message = "it is reached by others"
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.task.referenced_security_group_id == module.balancer.security_group_id && aws_vpc_security_group_ingress_rule.task.cidr_ipv4 == null && !one(aws_ecs_service.this.network_configuration).assign_public_ip
    error_message = "the task is reached past the load balancer"
  }
  assert {
    condition     = aws_ecs_task_definition.this.task_role_arn == null && !aws_ecs_service.this.enable_execute_command
    error_message = "a CAD script can be somebody to the cloud"
  }
}

run "a_load_balancer_waits_as_long_as_there_is" {
  variables {
    exposure      = "public"
    allowed_cidrs = []
  }
  assert {
    condition     = module.balancer.made.idle_timeout == 4000 && module.balancer.made.listener == "HTTPS 443"
    error_message = "a tunnel would be cut before it has to be, or a credential cross in the clear"
  }
  assert {
    condition     = jsondecode(aws_ecs_task_definition.this.container_definitions)[0].stopTimeout == 120
    error_message = "what is being served is cut before it has to be"
  }
  assert {
    condition     = aws_ecs_service.this.desired_count == 1 && aws_ecs_service.this.deployment_maximum_percent == 100 && aws_ecs_service.this.deployment_minimum_healthy_percent == 0
    error_message = "there could be two servers"
  }
  assert {
    condition     = one(one(aws_ecs_task_definition.this.volume).efs_volume_configuration).transit_encryption == "ENABLED" && aws_efs_file_system.state[0].encrypted
    error_message = "the state is to be read on its way"
  }
}

run "it_is_somebody_where_it_is_told_to_be" {
  variables {
    instance_identity = true
    auth              = ["oidc"]
    token_secret_arn  = ""
    oidc              = [{ alias = "corp", issuer = "https://id.example.com", audiences = ["partcad"] }]
  }
  assert {
    condition     = aws_ecs_task_definition.this.task_role_arn == aws_iam_role.task[0].arn && length(jsondecode(aws_ecs_task_definition.this.container_definitions)[0].secrets) == 0
    error_message = "it is nobody, or has a token nobody asked for"
  }
}

run "it_is_done_before_it_is_stopped" {
  command = plan
  variables {
    server_config = { shutdown = { grace = 300 } }
  }
  expect_failures = [aws_ecs_task_definition.this]
}

run "a_token_is_somebody_s_to_make" {
  command = plan
  variables {
    token_secret_arn = ""
  }
  expect_failures = [aws_ecs_task_definition.this]
}

run "the_cache_is_the_task_s" {
  variables {
    exposure      = "private"
    allowed_cidrs = ["10.0.0.0/8"]
    cache         = { create = true }
    cache_readers = ["arn:aws:iam::123456789012:role/cad"]
  }
  assert {
    condition     = output.cache_url == { for one in jsondecode(aws_ecs_task_definition.this.container_definitions)[0].environment : one.name => one.value }.PC_CACHE_BUCKET && module.cache[0].made.private && output.cache_reader_role != null
    error_message = "the server is not told of a cache that is its own"
  }
  assert {
    condition     = aws_ecs_task_definition.this.task_role_arn == aws_iam_role.task[0].arn
    error_message = "the task is nobody"
  }
}

run "several_are_one" {
  variables {
    exposure      = "private"
    allowed_cidrs = ["10.0.0.0/8"]
    cache         = { create = true }
    replicas      = 3
  }
  assert {
    condition     = aws_ecs_service.this.desired_count == 3 && aws_ecs_service.this.deployment_minimum_healthy_percent == 100 && module.balancer.made.sticky == "lb_cookie 604800" && module.balancer.made.health == "/readyz"
    error_message = "a user would be a stranger each time, or one goes before there is another"
  }
  assert {
    condition     = module.config.config.workspaces.fixed && alltrue([for one in module.config.config.workspaces.list : one.readOnly])
    error_message = "one of them could have what the others have not"
  }
  assert {
    condition     = length(aws_efs_file_system.state) == 0 && length(aws_ecs_task_definition.this.volume) == 0 && length(jsondecode(aws_ecs_task_definition.this.container_definitions)[0].mountPoints) == 0 && startswith(module.config.config.workspaces.root, "/home/pc/server/")
    error_message = "two servers write into one state"
  }
}

run "what_one_built_the_others_have" {
  command = plan
  variables {
    exposure      = "private"
    allowed_cidrs = ["10.0.0.0/8"]
    replicas      = 2
  }
  expect_failures = [aws_ecs_task_definition.this]
}
