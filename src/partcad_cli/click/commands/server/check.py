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
    from partcad_service_json_rpc.__main__ import main

    ctx.exit(main(["--http", "--check", *(["--config", config_file] if config_file else [])]))
