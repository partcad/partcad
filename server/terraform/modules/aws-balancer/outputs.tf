# After the listener, for a service that cannot begin before it.
output "target_group_arn" {
  description = "What the server is put behind."
  value       = aws_lb_target_group.this.arn
  depends_on  = [aws_lb_listener.this, aws_vpc_security_group_ingress_rule.this, aws_vpc_security_group_egress_rule.this]
}

output "security_group_id" {
  description = "Who reaches the server."
  value       = aws_security_group.this.id
}

output "address" {
  description = "Its name, which the domain has to lead to."
  value       = aws_lb.this.dns_name
}

# For the tests of the modules it is part of.
output "made" {
  description = "What was made of what a caller asked for."
  value = {
    idle_timeout = aws_lb.this.idle_timeout
    internal     = aws_lb.this.internal
    listener     = "${aws_lb_listener.this.protocol} ${aws_lb_listener.this.port}"
    actions      = join(" ", aws_lb_listener.this.default_action[*].type)
    draining     = tonumber(aws_lb_target_group.this.deregistration_delay)
    sticky       = join(" ", [for one in aws_lb_target_group.this.stickiness : "${one.type} ${one.cookie_duration}"])
    health       = aws_lb_target_group.this.health_check[0].path
    allowed      = join(" ", [for rule in aws_vpc_security_group_ingress_rule.this : rule.cidr_ipv4])
    unverified   = join(" ", flatten([for rule in aws_lb_listener_rule.open : [for one in rule.condition : [for path in one.path_pattern : path.values]]]))
  }
}
