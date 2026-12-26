output "url" {
  description = "Where the server is, for 'pc remote add'."
  value       = "https://${var.domain}"
}

output "address" {
  description = "The load balancer's name, which 'domain' has to lead to unless 'zone_id' had it made."
  value       = module.balancer.address
}

output "role" {
  description = "Who the server is to AWS, with 'cache' or 'instance_identity': for a policy on what else it is to use."
  value       = one(aws_iam_role.task[*].name)
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}

output "cache_reader_role" {
  description = "The role 'cache_readers' assume to read it: the 'role_arn' of a profile on each one's machine, which 'pc remote use --cache-profile' names."
  value       = one(module.cache[*].reader_role)
}
