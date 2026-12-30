#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from .. import config_option
from . import ask


@click.command(help="Have the server stop serving a workspace that was added to it. Its files stay where they are")
@click.argument("name", type=str)
@config_option
def cli(name, config_file) -> None:
    ask(config_file, "server.workspace.remove", {"name": name})
    click.echo("The workspace '%s' is served no more; its files are where they were" % name)
