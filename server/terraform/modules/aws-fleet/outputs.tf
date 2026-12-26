output "url" {
  description = "Where the servers are, for 'pc remote add'."
  value       = "https://${var.domain}"
}

output "address" {
  description = "The load balancer's name, which 'domain' has to lead to unless 'zone_id' had it made."
  value       = module.balancer.address
}

output "group" {
  description = "The Auto Scaling group, for 'aws autoscaling describe-auto-scaling-groups'."
  value       = aws_autoscaling_group.this.name
}

output "log_group" {
  description = "The CloudWatch log group with a line for each request, of every machine."
  value       = aws_cloudwatch_log_group.this.name
}

output "role" {
  description = "Who the machines are to AWS: for a policy on what else they are to use, with 'instance_identity'."
  value       = aws_iam_role.this.name
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}

output "cache_reader_role" {
  description = "The role 'cache_readers' assume to read it: the 'role_arn' of a profile on each one's machine, which 'pc remote use --cache-profile' names."
  value       = one(module.cache[*].reader_role)
}
