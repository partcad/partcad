# An Application Load Balancer in front of a PartCAD server, with its rules. What 'aws-vm',
# 'aws-ecs' and 'aws-fleet' share, and not a module to use on its own.

resource "aws_security_group" "this" {
  name_prefix = "${var.name}-balancer-"
  description = "The load balancer of the PartCAD server ${var.name}"
  vpc_id      = var.vpc_id
  tags        = var.tags

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_vpc_security_group_ingress_rule" "this" {
  for_each          = toset(length(var.allowed_cidrs) > 0 || !var.public ? var.allowed_cidrs : ["0.0.0.0/0"])
  security_group_id = aws_security_group.this.id
  description       = "HTTPS"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  cidr_ipv4         = each.value
}

resource "aws_vpc_security_group_egress_rule" "this" {
  security_group_id            = aws_security_group.this.id
  description                  = "The server"
  ip_protocol                  = "tcp"
  from_port                    = 8017
  to_port                      = 8017
  referenced_security_group_id = var.server_security_group_id
}

resource "aws_lb" "this" {
  name               = var.name
  load_balancer_type = "application"
  internal           = !var.public
  subnets            = var.subnet_ids
  security_groups    = [aws_security_group.this.id]
  # The most there is. The server's ping, every 20 s, is what keeps a tunnel from being idle.
  idle_timeout               = 4000
  drop_invalid_header_fields = true
  tags                       = var.tags
}

resource "aws_lb_target_group" "this" {
  name   = var.name
  vpc_id = var.vpc_id
  # An address, for a task that has a network interface of its own; or an instance.
  target_type = var.target_type
  port        = 8017
  protocol    = "HTTP"
  # Longer than the server takes to finish what it is serving.
  deregistration_delay = var.drain_seconds
  dynamic "stickiness" {
    for_each = var.sticky ? [1] : []
    content {
      type = "lb_cookie"
      # The most there is: whoever comes back within a week finds what they left, where the machine is there.
      cookie_duration = 604800
    }
  }
  health_check {
    path                = var.health_path
    interval            = 15
    timeout             = 10
    unhealthy_threshold = 8
  }
  tags = var.tags
}

resource "aws_lb_listener" "this" {
  load_balancer_arn = aws_lb.this.arn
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
    target_group_arn = aws_lb_target_group.this.arn
  }
  tags = var.tags
}

# What the server tells anybody, and asks nobody who they are for.
resource "aws_lb_listener_rule" "open" {
  count        = var.load_balancer_jwt != null ? 1 : 0
  listener_arn = aws_lb_listener.this.arn
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.this.arn
  }
  condition {
    path_pattern {
      values = ["/healthz", "/readyz", "/v1/info", "/.well-known/oauth-protected-resource"]
    }
  }
  tags = var.tags
}

resource "aws_route53_record" "this" {
  count   = var.zone_id != "" ? 1 : 0
  zone_id = var.zone_id
  name    = var.domain
  type    = "A"
  alias {
    name                   = aws_lb.this.dns_name
    zone_id                = aws_lb.this.zone_id
    evaluate_target_health = false
  }
}
