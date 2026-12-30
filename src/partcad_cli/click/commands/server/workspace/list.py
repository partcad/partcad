#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from .. import config_option
from . import ask, standing


@click.command(help="List the workspaces you may use, where their files come from and how they stand")
@config_option
def cli(config_file) -> None:
    entries = ask(config_file, "server.workspace.list", {})["workspaces"]
    for entry in entries:
        said = [entry["name"], entry["source"], entry["state"], "in use" if entry["connections"] else "", entry["role"]]
        click.echo("\t".join([*said, standing(entry)]).rstrip())
    if not entries:
        click.echo("There are no workspaces here for you")
