#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from .. import config_option
from . import ask, standing


@click.command(
    help="Fetch a workspace the server cloned, and move it to its ref. One with changes of its own is left as it is"
)
@click.argument("name", type=str)
@click.option("--discard", is_flag=True, help="Throw away what was changed or committed there and is nowhere else")
@config_option
def cli(name, discard, config_file) -> None:
    synced = ask(config_file, "server.workspace.sync", {"name": name, **({"discard": True} if discard else {})})
    click.echo("%s is %s%s" % (name, "" if synced["moved"] else "still ", standing(synced)))
