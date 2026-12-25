output "url" {
  description = "Where the server is, for 'pc remote add'."
  value       = var.exposure == "none" ? "http://localhost:8017" : "https://${var.domain}"
}

output "address" {
  description = "The load balancer's name, which 'domain' has to lead to unless 'zone_id' had it made."
  value       = local.balanced ? module.balancer[0].address : null
}

output "token_secret" {
  description = "The secret the server's first token is in: read it with 'aws secretsmanager get-secret-value --secret-id'."
  value       = try(aws_secretsmanager_secret.token[0].name, null)
}

output "tunnel" {
  description = "With exposure = 'none': what makes 'url' lead there."
  value       = local.balanced ? null : "aws ssm start-session --target ${aws_instance.this.id} --document-name AWS-StartPortForwardingSession --parameters portNumber=8017,localPortNumber=8017"
}

output "role" {
  description = "Who the server's machine is to AWS: for a policy on a cache's bucket, with 'instance_identity'."
  value       = aws_iam_role.this.name
}
