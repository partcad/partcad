#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from . import config_option


@click.command(help="Say whether a PartCAD server would start with its configuration")
@config_option
@click.pass_context
def cli(ctx, config_file) -> None:
    from partcad_server.__main__ import serve

    ctx.exit(serve(config_file, None, check=True))
