#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#

import rich_click as click

from partcad_utils import garage

from ....workshop import refusals


@click.command(help="Make an empty garage called NAME")
@click.option("--desc", type=str, help="What the garage is, in words", show_envvar=True)
@click.argument("name", type=str)
def cli(name, desc):
    with refusals():
        with garage.changing_garages():
            garage.add_garage(name, desc)
    click.echo("Added the garage '%s'." % name)
