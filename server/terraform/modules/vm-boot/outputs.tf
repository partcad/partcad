output "script" {
  description = "What the machine runs as it starts, as root. The same each time: it makes what is not there."
  value       = local.script
}

output "config" {
  description = "The server's configuration, whole."
  value       = module.config.config
}
