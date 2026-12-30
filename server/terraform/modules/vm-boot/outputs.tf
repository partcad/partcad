output "script" {
  description = "What the machine runs as it starts, as root. The same each time: it makes what is not there."
  value       = local.script
}

output "address" {
  description = "What the server listens on: the machine's address itself where it is on the machine's network, and all of its container's otherwise."
  value       = var.server_identity ? "${var.bind}:8017" : "0.0.0.0:8017"
}

output "beside" {
  description = "What the server sees Caddy as, which is on the machine's network."
  value       = var.server_identity ? "127.0.0.1/32" : "172.17.0.1/32"
}

output "config" {
  description = "The server's configuration, whole."
  value       = module.config.config
}

output "environment" {
  description = "PC_* of the server's own PartCAD."
  value       = var.partcad_env
}
