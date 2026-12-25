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
    # What `partcad-server` runs, imported here: `pc --help` imports every command
    # module, and an HTTP server is not a cheap one.
    from partcad_server.__main__ import serve

    verbose = logging.getLogger("partcad").getEffectiveLevel() <= logging.DEBUG
    ctx.exit(serve(config_file, None, verbose=verbose))
