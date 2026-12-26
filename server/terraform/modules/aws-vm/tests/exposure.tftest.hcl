# Specifications 37 to 39 of docs/design/server.md. AWS is mocked: nothing is made.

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
  mock_resource "aws_ebs_volume" {
    defaults = {
      id = "vol-0123456789abcdef0"
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      id = "partcad-server-1"
    }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = {
      arn = "arn:aws:secretsmanager:eu-central-1:123456789012:secret:partcad-token-1"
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
  workspaces = [
    { name = "robot", git = { url = "https://github.com/example/robot.git", ref = "main" } }
  ]
}

run "nobody_reaches_it_but_by_session_manager" {
  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.machine) == 0
    error_message = "there is a way in"
  }
  assert {
    condition     = length(module.balancer) == 0
    error_message = "there is a load balancer"
  }
  assert {
    condition     = endswith(aws_iam_role_policy_attachment.session_manager.policy_arn, "/AmazonSSMManagedInstanceCore")
    error_message = "there is no way in at all"
  }
  assert {
    condition     = strcontains(module.boot.script, "--publish 127.0.0.1:8017:8017")
    error_message = "the port is not published on the machine's loopback alone"
  }
  assert {
    condition     = aws_instance.this.metadata_options[0].http_tokens == "required" && aws_instance.this.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "a CAD script can be the machine"
  }
  assert {
    condition     = strcontains(module.boot.script, "nvme-Amazon_Elastic_Block_Store_vol0123456789abcdef0")
    error_message = "the machine does not know its disk"
  }
  assert {
    condition     = length(module.boot.script) <= 16384
    error_message = "it is over what EC2 takes"
  }
}

run "the_network_it_is_in_reaches_it" {
  variables {
    exposure        = "private"
    domain          = "partcad.corp.example.com"
    certificate_arn = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
    allowed_cidrs   = ["10.0.0.0/8"]
    network = {
      vpc_id                   = "vpc-1"
      subnet_id                = "subnet-1"
      load_balancer_subnet_ids = ["subnet-2", "subnet-3"]
    }
  }
  assert {
    condition     = module.balancer[0].made.internal && module.balancer[0].made.allowed == "10.0.0.0/8"
    error_message = "it is reached by others"
  }
  assert {
    condition     = length(module.network) == 0 && aws_security_group.machine.vpc_id == "vpc-1" && aws_instance.this.associate_public_ip_address == false
    error_message = "it is not in the network that was named"
  }
}

run "a_load_balancer_waits_as_long_as_there_is" {
  variables {
    exposure        = "public"
    domain          = "partcad.example.com"
    certificate_arn = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
  }
  assert {
    condition     = module.balancer[0].made.idle_timeout == 4000 && !module.balancer[0].made.internal
    error_message = "a tunnel would be cut before it has to be"
  }
  assert {
    condition     = module.balancer[0].made.listener == "HTTPS 443"
    error_message = "a credential would cross in the clear"
  }
  assert {
    condition     = aws_vpc_security_group_ingress_rule.machine[0].cidr_ipv4 == null && aws_vpc_security_group_ingress_rule.machine[0].referenced_security_group_id == module.balancer[0].security_group_id
    error_message = "the machine is reached past the load balancer"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].trustedProxies) == "10.80.0.0/24 10.80.0.0/24"
    error_message = "every client would be one address"
  }
  assert {
    condition     = module.balancer[0].made.unverified == "" && module.balancer[0].made.actions == "forward"
    error_message = "there is something nobody asked for"
  }
}

run "the_load_balancer_verifies_too" {
  variables {
    exposure        = "public"
    domain          = "partcad.example.com"
    certificate_arn = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
    allowed_cidrs   = ["198.51.100.0/24"]
    auth            = ["oidc"]
    oidc            = [{ alias = "corp", issuer = "https://id.example.com", audiences = ["partcad"] }]
    load_balancer_jwt = {
      issuer        = "https://id.example.com"
      jwks_endpoint = "https://id.example.com/keys"
    }
  }
  assert {
    condition     = module.balancer[0].made.actions == "jwt-validation forward" && !strcontains(module.balancer[0].made.unverified, "connect")
    error_message = "the load balancer verifies nothing"
  }
  assert {
    condition     = join(" ", module.boot.config.listen[0].auth) == "oidc" && module.boot.config.auth.oidc[0].issuer == "https://id.example.com"
    error_message = "the server verifies nothing"
  }
  assert {
    condition     = module.balancer[0].made.allowed == "198.51.100.0/24"
    error_message = "everybody is let through"
  }
  assert {
    condition     = length(aws_secretsmanager_secret.token) == 0
    error_message = "there is a token nobody asked for"
  }
}

run "a_certificate_is_asked_for" {
  command = plan
  variables {
    exposure = "public"
    domain   = "partcad.example.com"
  }
  expect_failures = [aws_instance.this]
}

run "a_private_one_says_for_whom" {
  command = plan
  variables {
    exposure        = "private"
    domain          = "partcad.example.com"
    certificate_arn = "arn:aws:acm:eu-central-1:123456789012:certificate/1"
  }
  expect_failures = [aws_instance.this]
}

run "no_credential_goes_into_the_state" {
  command = plan
  variables {
    partcad_env = { PC_REMOTE_SANDBOX_TOKEN = "x" }
  }
  expect_failures = [var.partcad_env]
}

run "the_cache_is_the_server_s_and_no_script_s" {
  variables {
    cache         = { create = true }
    cache_readers = ["arn:aws:iam::123456789012:role/cad"]
  }
  assert {
    condition     = output.cache_url == module.boot.environment.PC_CACHE_BUCKET && module.cache[0].made.private && output.cache_reader_role != null
    error_message = "the server is not told of a cache that is its own"
  }
  assert {
    condition     = strcontains(module.boot.script, " --network host ") && !strcontains(module.boot.script, "--publish") && module.boot.config.listen[0].address == "127.0.0.1:8017"
    error_message = "the server is not somebody, or is reached past the machine's loopback"
  }
  assert {
    condition     = strcontains(module.boot.script, "ExecStartPre=/usr/local/sbin/partcad-no-identity") && aws_instance.this.metadata_options[0].http_put_response_hop_limit == 1
    error_message = "a CAD script can be the machine"
  }
}
