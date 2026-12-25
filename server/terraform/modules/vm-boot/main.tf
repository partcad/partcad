locals {
  # The state directory and the workspaces are at the same path in the container and on the
  # machine, so that a path in a log is one that can be looked at.
  root = "/var/lib/partcad"

  own = merge(
    {
      diagnostics = { listen = null }
      workspaces  = { root = "${local.root}/workspaces", list = var.workspaces }
      shutdown    = { grace = 60 }
    },
    var.config,
  )

  # A section over a section, and anything else as it is said.
  config = merge(
    local.own,
    var.server_config,
    {
      for key, value in local.own : key => merge(value, var.server_config[key])
      if contains(keys(var.server_config), key) && can(merge(value, var.server_config[key]))
    },
  )

  grace = try(local.config.shutdown.grace, 30)

  caddyfile = {
    ""       = ""
    acme     = "${var.domain} {\n\treverse_proxy 127.0.0.1:8017\n}\n"
    internal = "${var.domain} {\n\ttls internal\n\treverse_proxy 127.0.0.1:8017\n}\n"
  }[var.caddy]

  script = templatefile("${path.module}/boot.sh.tftpl", {
    image         = "${var.image}:${var.partcad_version}"
    root          = local.root
    config        = base64encode(yamlencode(local.config))
    environment   = base64encode(join("", [for name, value in var.partcad_env : "${name}=${value}\n"]))
    bind          = var.bind
    caddy         = var.caddy
    caddyfile     = base64encode(local.caddyfile)
    state_device  = var.state_device
    stop_seconds  = local.grace + 30
    publish_token = var.publish_token
    prepare       = var.prepare
    identity      = var.instance_identity
    once          = var.runs_once
  })
}
