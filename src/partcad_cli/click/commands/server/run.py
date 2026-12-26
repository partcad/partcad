#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import logging

import rich_click as click

from . import config_option


@click.command(help="Run a PartCAD server in the foreground, until it is told to stop")
@config_option
@click.pass_context
def cli(ctx, config_file) -> None:
    # Imported here: `pc --help` imports every command module, and an HTTP server
    # is not a cheap one.
    from partcad_service_json_rpc.__main__ import main

    argv = ["--http", *(["--config", config_file] if config_file else [])]
    if logging.getLogger("partcad").getEffectiveLevel() <= logging.DEBUG:
        argv.append("--verbose")
    ctx.exit(main(argv))
