locals {
  # The state directory and the workspaces are at the same path in the container and on the
  # machine, so that a path in a log is one that can be looked at.
  root = "/var/lib/partcad"

  grace = try(module.config.config.shutdown.grace, 30)

  caddyfile = {
    ""       = ""
    acme     = "${var.domain} {\n\treverse_proxy 127.0.0.1:8017\n}\n"
    internal = "${var.domain} {\n\ttls internal\n\treverse_proxy 127.0.0.1:8017\n}\n"
  }[var.caddy]

  script = templatefile("${path.module}/boot.sh.tftpl", {
    image         = "${var.image}:${var.partcad_version}"
    root          = local.root
    config        = base64encode(yamlencode(module.config.config))
    environment   = base64encode(join("", [for name, value in var.partcad_env : "${name}=${value}\n"]))
    network       = var.server_identity ? "--network host" : "--publish ${var.bind}:8017:8017"
    caddy         = var.caddy
    caddyfile     = base64encode(local.caddyfile)
    state_device  = var.state_device
    stop_seconds  = local.grace + 30
    publish_token = var.publish_token
    prepare       = var.prepare
    identity      = var.instance_identity
    once          = var.runs_once
    fetch_tokens  = try(var.fleet.fetch_tokens, "")
    fetch_config  = try(var.fleet.fetch_config, "")
    ready         = try(var.fleet.ready, "")
    leaving       = try(var.fleet.leaving, "")
    left          = try(var.fleet.left, "")
    log_options   = var.log_options
  })
}

module "config" {
  source        = "../server-config"
  root          = local.root
  config        = var.config
  server_config = var.server_config
  workspaces    = var.workspaces
  fleet         = var.fleet != null
}
