output "url" {
  description = "Where the server is, for 'pc remote add'."
  value       = "https://${var.domain}"
}

output "address" {
  description = "The load balancer's name, which 'domain' has to lead to unless 'zone_id' had it made."
  value       = module.balancer.address
}

output "role" {
  description = "Who the server is to AWS, with 'instance_identity': for a policy on a cache's bucket."
  value       = one(aws_iam_role.task[*].name)
}
