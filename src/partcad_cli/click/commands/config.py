#
# PartCAD, 2025
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

import partcad as pc
from partcad_utils.config_report import report_lines

from ..cli_context import CliContext


@click.command(help="Show the current user configuration")
@click.pass_obj
def cli(cli_ctx: CliContext) -> None:
    with pc.telemetry.set_context(cli_ctx.otel_context):
        # ctx: pc.Context = cli_ctx.get_partcad_context()

        for line in report_lines(pc.user_config):
            pc.logging.info(line)
        # What '--verbose' has to say of this command, and 'features/config.feature' looks for.
        pc.logging.debug("File: %s" % pc.user_config.get_config_dir())
