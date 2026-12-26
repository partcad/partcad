output "url" {
  description = "Where the server is, for 'pc remote add'."
  value       = var.exposure == "none" ? "http://localhost:8017" : "https://${var.domain}"
}

output "address" {
  description = "What 'domain' has to lead to, with exposure = 'public'."
  value       = local.public ? google_compute_global_address.this[0].address : null
}

output "token_secret" {
  description = "The secret the server's first token is in, by name: read it with 'gcloud secrets versions access latest --secret'."
  value       = try(google_secret_manager_secret.token[0].secret_id, null)
}

output "tunnel" {
  description = "With exposure = 'none': what makes 'url' lead there. The machine's name is in 'gcloud compute instance-groups managed list-instances'."
  value       = var.exposure == "none" ? "gcloud compute ssh --tunnel-through-iap --project ${var.project} --zone ${var.zone} <machine> -- -N -L 8017:localhost:8017" : null
}

output "service_account" {
  description = "Who the server is to Google Cloud: for a role on what else it is to use, with 'instance_identity'."
  value       = google_service_account.this.email
}

output "certificate_authority" {
  description = "With exposure = 'private': the file on the machine with the certificate of the authority that signed the server's, for 'pc remote add --ca-file'."
  value       = var.exposure == "private" ? "/var/lib/partcad/caddy/caddy/pki/authorities/local/root.crt" : null
}

output "cache_url" {
  description = "Where the cache is, for 'cacheBucket' of whoever reads it without 'pc remote use'."
  value       = one(module.cache[*].url)
}
