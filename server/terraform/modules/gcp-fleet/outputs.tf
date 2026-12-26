output "url" {
  description = "Where the servers are, for 'pc remote add'."
  value       = "https://${var.domain}"
}

output "address" {
  description = "The load balancer's address, which 'domain' has to lead to."
  value       = local.address
}

output "group" {
  description = "The managed instance group, for 'gcloud compute instance-groups managed list-instances --region'."
  value       = google_compute_region_instance_group_manager.this.name
}

output "service_account" {
  description = "Who the machines are to Google Cloud: for a role on what else they are to use, with 'instance_identity'."
  value       = google_service_account.this.email
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}
