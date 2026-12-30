# Specifications 37 to 39, 61, 62 and 70 of docs/design/server.md. AWS is mocked: nothing is made.

mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_availability_zones" {
    defaults = {
      names = ["eu-central-1a", "eu-central-1b", "eu-central-1c"]
    }
  }
  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }
  mock_data "aws_region" {
    defaults = {
      region = "eu-central-1"
    }
  }
  mock_data "aws_subnet" {
    defaults = {
      cidr_block        = "10.80.0.0/24"
      availability_zone = "eu-central-1a"
    }
  }
  mock_data "aws_ssm_parameter" {
    defaults = {
      insecure_value = "ami-0123456789abcdef0"
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      id = "partcad-server-1"
    }
  }
  mock_resource "aws_launch_template" {
    defaults = {
      id = "lt-0123456789abcdef0"
    }
  }
  mock_resource "aws_iam_instance_profile" {
    defaults = {
      arn = "arn:aws:iam::123456789012:instance-profile/cad-server-1"
    }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = {
      arn = "arn:aws:logs:eu-central-1:123456789012:log-group:/partcad/cad"
    }
  }
  mock_data "aws_secretsmanager_secret" {
    defaults = {
      arn = "arn:aws:secretsmanager:eu-central-1:123456789012:secret:cad-tokens-1"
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
  name            = "cad"
  domain          = "cad.example.com"
  certificate_arn = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
  allowed_cidrs   = ["10.0.0.0/8"]
  tokens_secret   = "cad-tokens"
  cache           = { create = true }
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
    condition     = aws_autoscaling_group.this.min_size == 3 && aws_autoscaling_group.this.max_size == 12
    error_message = "the group is not between the two"
  }
  assert {
    condition     = one(one(aws_autoscaling_policy.busy.target_tracking_configuration).predefined_metric_specification).predefined_metric_type == "ASGAverageCPUUtilization" && one(aws_autoscaling_policy.busy.target_tracking_configuration).target_value == 60
    error_message = "it does not grow with the work"
  }
  assert {
    condition     = module.boot.config.workspaces.fixed && alltrue([for one in module.boot.config.workspaces.list : one.readOnly]) && length(module.boot.config.workspaces.list) == 2
    error_message = "one of them could have what the others have not"
  }
  assert {
    condition     = join(" ", module.boot.config.warmup.workspaces) == "robot" && module.boot.config.warmup.timeout == 900
    error_message = "a new one is sent people it is not ready for"
  }
  assert {
    condition     = length(regexall("(?m)^ExecStart=/usr/bin/docker run .*--name partcad-server ", module.boot.script)) == 1
    error_message = "there is not one server on each"
  }
  assert {
    condition     = one(one(aws_autoscaling_group.this.instance_refresh).preferences).min_healthy_percentage == 100
    error_message = "one goes before there is another"
  }
}

run "a_user_is_kept_where_they_were_and_a_machine_finishes" {
  assert {
    condition     = module.balancer.made.sticky == "lb_cookie 604800" && module.balancer.made.idle_timeout == 4000 && module.balancer.made.health == "/readyz"
    error_message = "a user would be a stranger each time, or a tunnel cut before it has to be"
  }
  assert {
    condition     = module.balancer.made.draining == 900 && module.boot.config.shutdown.grace == 900
    error_message = "what is being served is cut"
  }
  assert {
    condition = { for hook in aws_autoscaling_group.this.initial_lifecycle_hook : hook.lifecycle_transition => [hook.heartbeat_timeout, hook.default_result] } == {
      "autoscaling:EC2_INSTANCE_LAUNCHING"   = [1800, "ABANDON"]
      "autoscaling:EC2_INSTANCE_TERMINATING" = [1200, "CONTINUE"]
    }
    error_message = "the group does not wait for a machine to be ready, or to have finished"
  }
  assert {
    condition     = strcontains(module.boot.script, "partcad-leaving.service") && strcontains(module.boot.script, "--lifecycle-hook-name 'cad-left'") && strcontains(module.boot.script, "--lifecycle-hook-name 'cad-ready'")
    error_message = "a machine does not say so"
  }
}

run "nobody_reaches_one_but_by_the_load_balancer" {
  assert {
    condition     = aws_vpc_security_group_ingress_rule.machine.cidr_ipv4 == null && aws_vpc_security_group_ingress_rule.machine.referenced_security_group_id == module.balancer.security_group_id
    error_message = "a machine is reached past the load balancer"
  }
  assert {
    condition     = module.balancer.made.internal && module.balancer.made.allowed == "10.0.0.0/8" && module.balancer.made.listener == "HTTPS 443"
    error_message = "it is reached by others, or in the clear"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].trustedProxies) == "10.80.0.0/24 10.80.0.0/24" && module.boot.config.listen[0].address == "0.0.0.0:8017"
    error_message = "every client would be one address"
  }
  assert {
    condition     = one(aws_launch_template.this.metadata_options).http_tokens == "required" && one(aws_launch_template.this.metadata_options).http_put_response_hop_limit == 1
    error_message = "a CAD script can be the machine"
  }
}

run "the_cache_is_every_machine_s" {
  variables {
    cache_readers = ["arn:aws:iam::123456789012:role/cad"]
  }
  assert {
    condition     = output.cache_url == module.boot.environment.PC_CACHE_BUCKET && module.cache[0].made.private && output.cache_reader_role != null
    error_message = "the servers are not told of a cache that is their own"
  }
  assert {
    condition     = alltrue([for disk in aws_launch_template.this.block_device_mappings : one(disk.ebs).delete_on_termination == "true" && one(disk.ebs).encrypted == "true"])
    error_message = "a disk is left behind by every machine that goes"
  }
}

run "the_internet_reaches_it_and_says_who_it_is" {
  variables {
    exposure      = "public"
    allowed_cidrs = []
    auth          = ["oidc"]
    tokens_secret = ""
    oidc          = [{ alias = "corp", issuer = "https://id.example.com", audiences = ["partcad"] }]
  }
  assert {
    condition     = !module.balancer.made.internal && module.balancer.made.allowed == "0.0.0.0/0" && module.boot.config.auth.oidc[0].alias == "corp"
    error_message = "it is not reached, or not told whom to believe"
  }
  assert {
    condition     = !strcontains(module.boot.script, "secretsmanager")
    error_message = "a secret is asked for that there is not"
  }
}

run "private_repositories_are_read_with_a_secret_s_credential" {
  variables {
    config_secret = "cad-config"
  }
  assert {
    condition     = strcontains(module.boot.script, "--volume /etc/partcad/config.yaml:/home/pc/.partcad/config.yaml:ro") && length(data.aws_secretsmanager_secret.config) == 1
    error_message = "the servers are not given it"
  }
}

run "no_machine_makes_a_token" {
  command = plan
  variables {
    tokens_secret = ""
  }
  expect_failures = [aws_launch_template.this]
}

run "what_one_built_the_others_have" {
  command = plan
  variables {
    cache = null
  }
  expect_failures = [aws_launch_template.this]
}

run "a_private_one_says_for_whom" {
  command = plan
  variables {
    allowed_cidrs = []
  }
  expect_failures = [aws_launch_template.this]
}

run "nobody_makes_one_of_them_another" {
  command = plan
  variables {
    server_config = { workspaces = { list = [{ name = "robot", directory = "/srv/robot" }] } }
  }
  expect_failures = [aws_launch_template.this]
}
