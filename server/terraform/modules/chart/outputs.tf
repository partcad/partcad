output "values" {
  description = "What the chart is installed with, by the module's own account."
  value       = local.values
}

output "release" {
  description = "The release, once it is there."
  value       = helm_release.this.name
}
